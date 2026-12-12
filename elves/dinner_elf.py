"""Dinner elf: plans Christmas Eve dinner. Can read Elf-Dinner only.

The grocery API is a stand-in: the elf proves it holds a working credential (read from 1Password)
without ever returning it, then returns the menu and shopping list.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from chief.common import run_elf_main  # noqa: E402

GROCERY_KEY = "op://Elf-Dinner/Grocery API/credential"
MENUS = {
    "vegetarian": ["Roast squash with sage", "Mushroom wellington", "Gingerbread pudding"],
    "default": ["Roast turkey with cranberry", "Maple-glazed carrots", "Gingerbread pudding"],
}


async def work(elf, task):
    key = await elf.resolve(GROCERY_KEY)
    if key is None:
        return {"status": "refused", "reason": f"1Password would not give me {GROCERY_KEY}"}
    style = "vegetarian" if "veg" in task["task"].lower() else "default"
    menu = MENUS[style]
    guests = int(task.get("guests") or 6)
    return {
        "status": "done",
        "summary": f"Dinner for {guests}: " + ", ".join(menu),
        "menu": menu,
        "grocery_order": f"Stand-in order for {guests} placed with the grocery key from Elf-Dinner",
    }


if __name__ == "__main__":
    run_elf_main("dinner", work)
