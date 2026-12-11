#!/usr/bin/env python3
"""Made-up demo data, to try the app or take screenshots without a real ledger.

Two invented people (Alex and Sam, living in Vienna), a few recipes, places on the
dates map, games, plants, chores with two months of who did what, and a budget
with bills and two months of spending, eight weeks of private check-ins, a car,
some links and ideas. Only into an empty ledger in its own data folder:

    export HEARTH_DATA_DIR=/tmp/hearth-demo
    (cd hearth && .venv/bin/python -m alembic upgrade head)
    hearth/.venv/bin/python scripts/seed/seed_demo.py

It refuses without HEARTH_DATA_DIR (the default is the real hearth.db) and
refuses a ledger that already has people, recipes or places.
"""
import os
import random
import sys
from datetime import date, timedelta

if not os.environ.get("HEARTH_DATA_DIR"):
    sys.exit("set HEARTH_DATA_DIR to a folder of its own: demo data never goes into the real ledger")

from sqlmodel import Session, select  # noqa: E402

from hearth.core import household  # noqa: E402
from hearth.core.models import (  # noqa: E402
    AskLog, Bill, BudgetCategory, Car, CheckIn, Chore, ChoreDone, ConvoQuestion, CookLog,
    DateEntry, Game, GamePlay, Idea, Link, Place, Plant, Recipe, RecipeIngredient, RecipeStep,
    Spend, User,
)
from hearth.core.state import ENGINE  # noqa: E402

VIENNA = (48.2082, 16.3738)

# (name, slug, minutes, servings, description, ingredients, steps)
RECIPES = [
    ("Shakshuka", "shakshuka", 35, 2, "Eggs poached in a spiced tomato and pepper sauce.",
     ["1 onion", "2 red peppers", "400 g chopped tomatoes", "4 eggs", "1 tsp cumin", "feta"],
     ["Soften the onion and peppers.", "Add cumin and tomatoes; simmer 10 minutes.",
      "Make four wells, crack in the eggs, cover until set.", "Crumble feta on top."]),
    ("Mushroom risotto", "mushroom-risotto", 45, 2, "Creamy arborio rice with mixed mushrooms.",
     ["250 g mushrooms", "160 g arborio rice", "1 l vegetable stock", "50 g parmesan", "1 shallot"],
     ["Brown the mushrooms; set aside.", "Toast the rice with the shallot.",
      "Add stock a ladle at a time, stirring, about 18 minutes.",
      "Stir in mushrooms and parmesan."]),
    ("Kaiserschmarrn", "kaiserschmarrn", 25, 2, "Torn, caramelised pancake with plum compote.",
     ["3 eggs", "150 ml milk", "100 g flour", "2 tbsp sugar", "butter", "plum compote"],
     ["Whisk yolks, milk and flour; fold in the beaten whites.",
      "Fry in butter, flip in pieces, tear with two forks.",
      "Caramelise with sugar; serve with the compote."]),
]

# (name, tags, lat, lon, visited, rating)
PLACES = [
    ("Café Sperl", "cafe", 48.1997, 16.3618, True, 9),
    ("Naschmarkt stalls", "market,restaurant", 48.1987, 16.3638, True, 8),
    ("Prater Hauptallee", "park", 48.2121, 16.4157, False, None),
    ("Albertina", "museum", 48.2048, 16.3683, False, None),
    ("Kahlenberg lookout", "viewpoint,hike", 48.2770, 16.3330, True, 10),
    ("Brunnenmarkt", "market,deli", 48.2116, 16.3381, False, None),
    ("Donauinsel", "park,lake", 48.2280, 16.4120, False, None),
    ("Burgkino", "theatre", 48.2033, 16.3664, True, 7),
]

# (text, audience, depth)
QUESTIONS = [
    ("What is a small thing I do that makes your day better?", "couples", "light"),
    ("Which trip would you take again tomorrow?", "couples", "light"),
    ("What did you believe at twenty that you no longer do?", "life", "deep"),
]

# (name, kind, players, remote_ok)
GAMES = [
    ("Codenames Duet", "board", "2", False),
    ("Decrypto", "party", "3-8", True),
    ("Exit: The Abandoned Cabin", "detective", "1-4", False),
]

# (name, every N days or None for whenever, days since last done). A chore is
# ticked every N days back from its last doing, for 60 days; whenever chores get
# a tick on the listed days. Two are due on the seeding day, so the section shows it.
CHORES = [
    ("Bins", 7, 7),
    ("Vacuum", 7, 9),
    ("Dishes", 1, 0),
    ("Bathroom", 14, 9),
    ("Change the sheets", 14, 3),
    ("Laundry", 4, 2),
    ("Mop the kitchen", 10, 4),
    ("Descale the kettle", None, 40),
]

# (name, species, room, water_days, last watered days ago)
PLANTS = [
    ("Monty", "Monstera deliciosa", "living room", 7, 3),
    ("Fern", "Nephrolepis exaltata", "bathroom", 3, 4),
    ("Olive", "Olea europaea", "balcony", 10, 2),
]

# Notes on some of Alex's check-ins; the screenshot is taken as Alex.
CHECKIN_NOTES = ["long day, early night", "walk along the Donaukanal", "work deadline",
                 "cooked together, nice evening", "slept badly", ""]

# (name, euros, every N months, due day, due month)
BILLS = [
    ("Rent", 1150, 1, 1, None),
    ("Electricity", 74, 1, 15, None),
    ("Internet", 39, 1, 20, None),
    ("Household insurance", 168, 12, 10, 3),
]

# (category, monthly limit in euros, [(note, euros)] picked from at random). Eating
# out also gets a big dinner on the seeding day, so the section shows a row over.
BUDGET = [
    ("Groceries", 450, [("Billa", 46.2), ("Hofer", 31.8), ("Spar", 22.4), ("Naschmarkt", 18.5)]),
    ("Eating out", 150, [("Lunch", 24.0), ("Pizza", 31.5), ("Café", 9.8)]),
    ("Transport", 80, [("Wiener Linien top-up", 15.0), ("ÖBB to Graz", 39.9)]),
    ("Home", 120, [("IKEA", 42.0), ("Drugstore", 17.3), ("Light bulbs", 8.9)]),
]


def main() -> None:
    with Session(ENGINE) as s:
        named = s.exec(select(User).where(User.display_name != "")).first()  # the two slots always exist
        if named or s.exec(select(Recipe)).first() or s.exec(select(Place)).first():
            sys.exit("this ledger is not empty: demo data only goes into a new one")
    household.set_names("Alex", "Sam")
    household.set_home(VIENNA)
    household.finish_setup()
    today = date.today()
    with Session(ENGINE) as s:
        for name, slug, minutes, servings, description, ingredients, steps in RECIPES:
            r = Recipe(name=name, slug=slug, total_minutes=minutes, servings=servings,
                       description=description)
            s.add(r)
            s.flush()
            s.add_all(RecipeIngredient(recipe_id=r.id, sort_order=i, line=line)
                      for i, line in enumerate(ingredients))
            s.add_all(RecipeStep(recipe_id=r.id, sort_order=i, text=text)
                      for i, text in enumerate(steps))
        for name, tags, lat, lon, visited, rating in PLACES:
            # a maps link: the Tonight picker only offers places you can navigate to
            maps_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
            s.add(Place(name=name, tags=tags, lat=lat, lon=lon, city="Vienna", country="AT",
                        maps_url=maps_url, list_name="Want to go",
                        visited=visited, rating=rating, geo_source="manual", tag_source="manual"))
        s.flush()
        sperl = s.exec(select(Place).where(Place.name == "Café Sperl")).one()
        s.add(DateEntry(went_on=today - timedelta(days=12), place_id=sperl.id, rating=5,
                        note="Melange and the Sunday papers"))
        s.add_all(Game(name=n, kind=k, players=p, remote_ok=r) for n, k, p, r in GAMES)
        s.add_all(ConvoQuestion(ordinal=i, text=q, audience=a, depth=d)
                  for i, (q, a, d) in enumerate(QUESTIONS, 1))
        s.flush()
        # A few things done together, for /us Lately.
        game = s.exec(select(Game)).first()
        question = s.exec(select(ConvoQuestion)).first()
        recipe = s.exec(select(Recipe)).first()
        game.played_count, game.last_played = 1, today - timedelta(days=3)
        question.asked = True
        s.add_all([GamePlay(game_id=game.id, played_on=today - timedelta(days=3)),
                   AskLog(question_id=question.id, asked_on=today - timedelta(days=3)),
                   CookLog(recipe_id=recipe.id, cooked_on=today - timedelta(days=5))])
        s.add_all(Plant(name=n, species=sp, room=room, water_days=every,
                        last_watered=today - timedelta(days=ago))
                  for n, sp, room, every, ago in PLANTS)
        who = random.Random(7)       # fixed, so every demo ledger matches the screenshot
        for name, every, ago in CHORES:
            c = Chore(name=name, every_days=every, last_done=today - timedelta(days=ago))
            s.add(c)
            s.flush()
            back = range(ago, 61, every) if every else (ago,)
            s.add_all(ChoreDone(chore_id=c.id, user_id=who.choice((1, 2)),
                                day=today - timedelta(days=d)) for d in back)
        s.add_all(Bill(name=n, cents=e * 100, every_months=every, due_day=day, due_month=month)
                  for n, e, every, day, month in BILLS)
        pick = random.Random(11)
        for name, limit, notes in BUDGET:
            c = BudgetCategory(name=name, monthly_cents=limit * 100)
            s.add(c)
            s.flush()
            for d in range(60, -1, -1):
                if pick.random() < (0.45 if name == "Groceries" else 0.12):
                    note, e = pick.choice(notes)
                    s.add(Spend(day=today - timedelta(days=d), cents=round(e * 100),
                                category_id=c.id, user_id=pick.choice((1, 1, 2)), note=note))
            if today.day < 8:          # early in a month the random days leave it bare
                for k, (note, e) in enumerate(notes[:2]):
                    s.add(Spend(day=today.replace(day=1), cents=round(e * 100),
                                category_id=c.id, user_id=1 + k % 2, note=note))
            if name == "Eating out":
                s.add(Spend(day=today, cents=16800, category_id=c.id, user_id=1,
                            note="Anniversary dinner"))
        feel = random.Random(5)
        for back in range(55, -1, -1):           # eight weeks; Sam has not checked in today
            for uid in (1, 2):
                if (uid == 2 and back == 0) or (back and feel.random() < 0.3):
                    continue
                s.add(CheckIn(user_id=uid, day=today - timedelta(days=back),
                              mood=feel.choice((2, 3, 3, 4, 4, 5)),
                              connection=feel.choice((3, 4, 4, 5)),
                              note=feel.choice(CHECKIN_NOTES) if uid == 1 else ""))
        s.add_all([
            Car(name="Skoda Octavia", plate="W-12345A", km=84200,
                service_due=today + timedelta(days=19), inspection_due=today + timedelta(days=140),
                insurance_due=today + timedelta(days=75)),
            Car(name="Renault 5 E-Tech", kind="want", cents=2_990_000,
                url="https://example.com/r5", notes="test drive in spring"),
            Link(name="Electricity portal", url="https://example.com/power", group="utilities"),
            Link(name="Shared account", url="https://example.com/bank", group="bank"),
            Link(name="Train tickets", url="https://example.com/rail", group="travel"),
            Idea(text="Herb box on the balcony", project="balcony", added_on=today - timedelta(days=9)),
            Idea(text="Fairy lights for the railing", project="balcony",
                 added_on=today - timedelta(days=4)),
            Idea(text="Weekend in Ljubljana", project="trips", status="planned",
                 added_on=today - timedelta(days=20)),
            Idea(text="Learn to make pierogi", added_on=today - timedelta(days=2)),
        ])
        s.commit()
    print(f"demo ledger ready in {os.environ['HEARTH_DATA_DIR']}")


if __name__ == "__main__":
    main()
