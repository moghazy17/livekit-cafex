"""Single source of truth for the Social Coffee drink menu."""

from __future__ import annotations

from typing import TypedDict


class MenuItem(TypedDict):
    name: str
    menu_item_id: int
    aliases: list[str]


MENU: list[MenuItem] = [
    {"name": "Espresso", "menu_item_id": 20000001, "aliases": ["espresso", "expresso"]},
    {
        "name": "Cappuccino",
        "menu_item_id": 20000002,
        "aliases": ["cappuccino", "capuccino", "cappucino"],
    },
    {"name": "Cortado", "menu_item_id": 20000003, "aliases": ["cortado"]},
    {"name": "Latte", "menu_item_id": 20000004, "aliases": ["latte", "regular latte"]},
    {
        "name": "Macchiato",
        "menu_item_id": 20000005,
        "aliases": ["macchiato", "machiato", "mocchiato"],
    },
    {"name": "Flat White", "menu_item_id": 20000006, "aliases": ["flat white"]},
    {"name": "Americano", "menu_item_id": 20000008, "aliases": ["americano", "americana"]},
    {"name": "Spanish Latte", "menu_item_id": 20000014, "aliases": ["spanish latte"]},
    {
        "name": "Iced Americano",
        "menu_item_id": 20000015,
        "aliases": ["iced americano", "ice americano"],
    },
    {"name": "Iced Latte", "menu_item_id": 20000016, "aliases": ["iced latte", "ice latte"]},
    {"name": "Hot Latte", "menu_item_id": 20000017, "aliases": ["hot latte"]},
    {"name": "Hot Americano", "menu_item_id": 20000018, "aliases": ["hot americano"]},
]


def get_menu_for_prompt() -> str:
    """Return a numbered list of canonical menu names for the system prompt."""

    return "\n".join(f"{index}. {item['name']}" for index, item in enumerate(MENU, start=1))


def find_item(name: str) -> MenuItem | None:
    """Find a menu item by exact canonical name, case-insensitively."""

    normalized = name.strip().casefold()
    for item in MENU:
        if item["name"].casefold() == normalized:
            return item
    return None
