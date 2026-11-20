"""Generate small, hand-designed toy SQLite databases.

Each schema deliberately contains the cases that make validation non-trivial:
self-references, 1:1 links, optional participation, weak entities, composite
foreign keys, M:N junction tables, and small-integer "decoy" columns (year,
rating, quantity...) whose values happen to fall inside other tables' ID ranges.
"""
from __future__ import annotations

import os
import random
import sqlite3

FIRST = ["Ava", "Ben", "Cara", "Dev", "Eli", "Fay", "Gus", "Hana", "Ivan", "Jade", "Kai",
         "Lena", "Milo", "Nia", "Omar", "Pia", "Quin", "Rosa", "Sam", "Tara", "Uma", "Vik"]
LAST = ["Kim", "Lopez", "Patel", "Smith", "Nguyen", "Okafor", "Rossi", "Berg", "Cohen", "Diaz"]
WORDS = ["Data", "River", "Stone", "Light", "Echo", "North", "Glass", "Iron", "Silver", "Maple",
         "Cedar", "Atlas", "Nova", "Orbit", "Pulse", "Quartz"]


def _name(r):
    return f"{r.choice(FIRST)} {r.choice(LAST)}"


def _title(r, n=2):
    return " ".join(r.sample(WORDS, n))


def _write(path, ddl, rows):
    if os.path.exists(path):
        os.remove(path)
    c = sqlite3.connect(path)
    c.executescript(ddl)
    for table, data in rows:
        if data:
            c.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(data[0]))})', data)
    c.commit()
    c.close()


def university(path, r):
    ddl = """
    CREATE TABLE department (dept_id INTEGER PRIMARY KEY, name TEXT NOT NULL, building TEXT);
    CREATE TABLE instructor (inst_id INTEGER PRIMARY KEY, name TEXT, salary INTEGER,
        dept_id INTEGER NOT NULL REFERENCES department(dept_id));
    CREATE TABLE student (stud_id INTEGER PRIMARY KEY, name TEXT, year INTEGER,
        major_dept INTEGER REFERENCES department(dept_id),
        advisor_id INTEGER REFERENCES instructor(inst_id));
    CREATE TABLE course (course_id TEXT PRIMARY KEY, title TEXT, credits INTEGER,
        dept_id INTEGER NOT NULL REFERENCES department(dept_id));
    CREATE TABLE enrollment (stud_id INTEGER REFERENCES student(stud_id),
        course_id TEXT REFERENCES course(course_id), grade TEXT, PRIMARY KEY (stud_id, course_id));
    CREATE TABLE prereq (course_id TEXT REFERENCES course(course_id),
        prereq_id TEXT REFERENCES course(course_id), PRIMARY KEY (course_id, prereq_id));
    """
    depts = [(i, f"Dept of {w}", f"Hall {chr(65 + i)}") for i, w in enumerate(WORDS[:8], 1)]
    inst = [(i, _name(r), r.randint(60, 150) * 1000, r.randint(1, 7)) for i in range(1, 41)]
    stud = [(i, _name(r), r.randint(1, 4), r.choice([None] + list(range(1, 9))),
             r.choice([None, None] + list(range(1, 41)))) for i in range(1, 301)]
    courses = [(f"C{100 + i}", _title(r), r.randint(1, 4), r.randint(1, 8)) for i in range(60)]
    cids = [c[0] for c in courses]
    enr = {(s, c) for s in range(1, 301) for c in r.sample(cids, r.randint(0, 5))}
    pre = {(a, b) for a in r.sample(cids, 25) for b in r.sample(cids, 2) if a != b}
    _write(path, ddl, [("department", depts), ("instructor", inst), ("student", stud),
                       ("course", courses),
                       ("enrollment", [(s, c, r.choice("ABCDF")) for s, c in sorted(enr)]),
                       ("prereq", sorted(pre))])


def library(path, r):
    ddl = """
    CREATE TABLE publisher (publisher_id INTEGER PRIMARY KEY, name TEXT, city TEXT);
    CREATE TABLE author (author_id INTEGER PRIMARY KEY, name TEXT, born INTEGER);
    CREATE TABLE book (isbn TEXT PRIMARY KEY, title TEXT, pages INTEGER, edition INTEGER,
        publisher_id INTEGER NOT NULL REFERENCES publisher(publisher_id));
    CREATE TABLE book_author (isbn TEXT REFERENCES book(isbn),
        author_id INTEGER REFERENCES author(author_id), PRIMARY KEY (isbn, author_id));
    CREATE TABLE member (member_id INTEGER PRIMARY KEY, name TEXT, joined_year INTEGER);
    CREATE TABLE member_card (card_no TEXT PRIMARY KEY, issued TEXT,
        member_id INTEGER NOT NULL UNIQUE REFERENCES member(member_id));
    CREATE TABLE loan (loan_id INTEGER PRIMARY KEY, loan_date TEXT, days INTEGER,
        isbn TEXT NOT NULL REFERENCES book(isbn),
        member_id INTEGER NOT NULL REFERENCES member(member_id));
    """
    pubs = [(i, f"{w} Press", r.choice(["Lincoln", "Omaha", "Denver"])) for i, w in enumerate(WORDS[:12], 1)]
    auth = [(i, _name(r), r.randint(1930, 1995)) for i in range(1, 81)]
    books = [(f"978-{1000 + i}", _title(r, 3), r.randint(90, 900), r.randint(1, 5), r.randint(1, 12))
             for i in range(200)]
    isbns = [b[0] for b in books]
    ba = {(b, a) for b in isbns for a in r.sample(range(1, 81), r.choice([1, 1, 1, 2, 3]))}
    mem = [(i, _name(r), r.randint(2010, 2026)) for i in range(1, 151)]
    cards = [(f"LC{5000 + m}", f"2025-0{r.randint(1, 9)}-1{r.randint(0, 9)}", m)
             for m in r.sample(range(1, 151), 120)]
    loans = [(i, f"2026-{r.randint(1, 10):02d}-{r.randint(1, 28):02d}", r.randint(1, 30),
              r.choice(isbns), r.randint(1, 150)) for i in range(1, 801)]
    _write(path, ddl, [("publisher", pubs), ("author", auth), ("book", books),
                       ("book_author", sorted(ba)), ("member", mem), ("member_card", cards),
                       ("loan", loans)])


def hospital(path, r):
    ddl = """
    CREATE TABLE specialty (specialty_id INTEGER PRIMARY KEY, title TEXT);
    CREATE TABLE doctor (doc_id INTEGER PRIMARY KEY, name TEXT,
        specialty_id INTEGER NOT NULL REFERENCES specialty(specialty_id));
    CREATE TABLE patient (pat_id INTEGER PRIMARY KEY, name TEXT, age INTEGER,
        primary_doc INTEGER REFERENCES doctor(doc_id));
    CREATE TABLE ward (ward_id INTEGER PRIMARY KEY, wname TEXT, floor INTEGER);
    CREATE TABLE bed (ward_id INTEGER REFERENCES ward(ward_id), bed_no INTEGER, kind TEXT,
        PRIMARY KEY (ward_id, bed_no));
    CREATE TABLE admission (adm_id INTEGER PRIMARY KEY, admitted TEXT,
        pat_id INTEGER NOT NULL REFERENCES patient(pat_id),
        ward_id INTEGER, bed_no INTEGER,
        FOREIGN KEY (ward_id, bed_no) REFERENCES bed(ward_id, bed_no));
    CREATE TABLE appointment (appt_id INTEGER PRIMARY KEY, room_no INTEGER, slot TEXT,
        pat_id INTEGER NOT NULL REFERENCES patient(pat_id),
        doc_id INTEGER NOT NULL REFERENCES doctor(doc_id));
    """
    spec = [(i, t) for i, t in enumerate(["Cardiology", "Oncology", "Pediatrics", "Neurology",
                                          "Surgery", "Radiology"], 1)]
    docs = [(i, "Dr " + _name(r), r.randint(1, 6)) for i in range(1, 31)]
    pats = [(i, _name(r), r.randint(1, 95), r.choice([None] + list(range(1, 31)))) for i in range(1, 401)]
    wards = [(i, f"Ward {w}", r.randint(1, 5)) for i, w in enumerate(WORDS[:10], 1)]
    beds = [(w, b, r.choice(["std", "icu"])) for w in range(1, 11) for b in range(1, r.randint(4, 12))]
    adm = []
    for i in range(1, 251):
        w, b, _ = r.choice(beds)
        adm.append((i, f"2026-0{r.randint(1, 9)}-{r.randint(10, 28)}", r.randint(1, 400),
                    *((w, b) if r.random() > 0.15 else (None, None))))
    appt = [(i, r.randint(1, 30), f"{r.randint(8, 17)}:00", r.randint(1, 400), r.randint(1, 30))
            for i in range(1, 901)]
    _write(path, ddl, [("specialty", spec), ("doctor", docs), ("patient", pats), ("ward", wards),
                       ("bed", beds), ("admission", adm), ("appointment", appt)])


def ecommerce(path, r):
    ddl = """
    CREATE TABLE category (cat_id INTEGER PRIMARY KEY, label TEXT,
        parent_cat INTEGER REFERENCES category(cat_id));
    CREATE TABLE product (prod_id INTEGER PRIMARY KEY, pname TEXT, price REAL, stock INTEGER,
        cat_id INTEGER NOT NULL REFERENCES category(cat_id));
    CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, name TEXT, email TEXT, tier INTEGER);
    CREATE TABLE address (addr_id INTEGER PRIMARY KEY, street TEXT, zip TEXT,
        customer_id INTEGER NOT NULL REFERENCES customer(customer_id));
    CREATE TABLE orders (order_id INTEGER PRIMARY KEY, placed TEXT,
        customer_id INTEGER NOT NULL REFERENCES customer(customer_id),
        ship_addr INTEGER REFERENCES address(addr_id));
    CREATE TABLE order_item (order_id INTEGER REFERENCES orders(order_id), line_no INTEGER,
        qty INTEGER, prod_id INTEGER NOT NULL REFERENCES product(prod_id),
        PRIMARY KEY (order_id, line_no));
    CREATE TABLE review (review_id INTEGER PRIMARY KEY, rating INTEGER, body TEXT,
        prod_id INTEGER NOT NULL REFERENCES product(prod_id),
        customer_id INTEGER NOT NULL REFERENCES customer(customer_id));
    """
    cats = [(i, w, None if i <= 4 else r.randint(1, 4)) for i, w in enumerate(WORDS[:14], 1)]
    prods = [(i, _title(r), round(r.uniform(2, 500), 2), r.randint(0, 50), r.randint(1, 14))
             for i in range(1, 121)]
    custs = [(i, _name(r), f"user{i}@shop.test", r.randint(1, 3)) for i in range(1, 251)]
    addrs = [(i, f"{r.randint(1, 999)} {r.choice(WORDS)} St", f"68{r.randint(100, 999)}",
              c) for i, c in enumerate([c for c in range(1, 251) for _ in range(r.choice([1, 1, 2]))], 1)]
    owner = {a[0]: a[3] for a in addrs}
    orders, items = [], []
    for o in range(1, 701):
        c = r.randint(1, 250)
        mine = [a for a, cc in owner.items() if cc == c]
        orders.append((o, f"2026-{r.randint(1, 10):02d}-{r.randint(1, 28):02d}", c,
                       r.choice(mine) if mine and r.random() > 0.1 else None))
        for ln in range(1, r.randint(1, 5) + 1):
            items.append((o, ln, r.randint(1, 6), r.randint(1, 120)))
    revs = [(i, r.randint(1, 5), "ok", r.randint(1, 120), r.randint(1, 250)) for i in range(1, 401)]
    _write(path, ddl, [("category", cats), ("product", prods), ("customer", custs),
                       ("address", addrs), ("orders", orders), ("order_item", items),
                       ("review", revs)])


def airline(path, r):
    ddl = """
    CREATE TABLE airport (code TEXT PRIMARY KEY, city TEXT, runways INTEGER);
    CREATE TABLE aircraft (tail_no TEXT PRIMARY KEY, model TEXT, seats INTEGER);
    CREATE TABLE pilot (pilot_id INTEGER PRIMARY KEY, name TEXT, hours INTEGER,
        base_airport TEXT NOT NULL REFERENCES airport(code));
    CREATE TABLE flight (flight_id INTEGER PRIMARY KEY, number TEXT, gate INTEGER,
        origin TEXT NOT NULL REFERENCES airport(code),
        dest TEXT NOT NULL REFERENCES airport(code),
        aircraft TEXT REFERENCES aircraft(tail_no));
    CREATE TABLE flight_crew (flight_id INTEGER REFERENCES flight(flight_id),
        pilot_id INTEGER REFERENCES pilot(pilot_id), role TEXT, PRIMARY KEY (flight_id, pilot_id));
    """
    codes = ["OMA", "LNK", "DEN", "ORD", "DFW", "MSP", "STL", "MCI", "ATL", "SEA", "SFO", "JFK"]
    aps = [(c, c.title() + " City", r.randint(1, 4)) for c in codes]
    acs = [(f"N{100 + i}UA", r.choice(["A320", "B737", "E175"]), r.choice([76, 150, 180]))
           for i in range(25)]
    pil = [(i, _name(r), r.randint(500, 20000), r.choice(codes)) for i in range(1, 61)]
    fl = []
    for i in range(1, 501):
        o, d = r.sample(codes, 2)
        fl.append((i, f"UA{r.randint(100, 999)}", r.randint(1, 40), o, d,
                   r.choice(acs)[0] if r.random() > 0.05 else None))
    crew = {(f, p) for f in range(1, 501) for p in r.sample(range(1, 61), 2)}
    _write(path, ddl, [("airport", aps), ("aircraft", acs), ("pilot", pil), ("flight", fl),
                       ("flight_crew", [(f, p, r.choice(["captain", "first officer"]))
                                        for f, p in sorted(crew)])])


def sports(path, r):
    ddl = """
    CREATE TABLE coach (coach_id INTEGER PRIMARY KEY, name TEXT, since INTEGER);
    CREATE TABLE venue (venue_id INTEGER PRIMARY KEY, vname TEXT, capacity INTEGER);
    CREATE TABLE team (team_id INTEGER PRIMARY KEY, city TEXT,
        coach_id INTEGER UNIQUE REFERENCES coach(coach_id),
        home_venue INTEGER NOT NULL REFERENCES venue(venue_id));
    CREATE TABLE player (player_id INTEGER PRIMARY KEY, name TEXT, jersey INTEGER,
        team_id INTEGER REFERENCES team(team_id));
    CREATE TABLE game (game_id INTEGER PRIMARY KEY, week INTEGER,
        home_team INTEGER NOT NULL REFERENCES team(team_id),
        away_team INTEGER NOT NULL REFERENCES team(team_id),
        venue_id INTEGER NOT NULL REFERENCES venue(venue_id));
    CREATE TABLE player_stat (game_id INTEGER REFERENCES game(game_id),
        player_id INTEGER REFERENCES player(player_id), points INTEGER,
        PRIMARY KEY (game_id, player_id));
    """
    coaches = [(i, _name(r), r.randint(2005, 2025)) for i in range(1, 19)]
    venues = [(i, f"{w} Arena", r.randint(5, 80) * 1000) for i, w in enumerate(WORDS[:14], 1)]
    teams = [(i, f"{w}ville", c, r.randint(1, 14))
             for i, (w, c) in enumerate(zip(WORDS[:16], r.sample(range(1, 19), 16)), 1)]
    teams[3] = (4, teams[3][1], None, teams[3][3])
    players = [(i, _name(r), r.randint(0, 99), r.choice([None] + list(range(1, 17)))) for i in range(1, 321)]
    games, stats = [], set()
    for g in range(1, 241):
        h, a = r.sample(range(1, 17), 2)
        games.append((g, r.randint(1, 18), h, a, r.randint(1, 14)))
        roster = [p[0] for p in players if p[3] in (h, a)]
        for p in r.sample(roster, min(8, len(roster))):
            stats.add((g, p))
    _write(path, ddl, [("coach", coaches), ("venue", venues), ("team", teams), ("player", players),
                       ("game", games), ("player_stat", [(g, p, r.randint(0, 40)) for g, p in sorted(stats)])])


def company(path, r):
    ddl = """
    CREATE TABLE department (dept_no INTEGER PRIMARY KEY, dname TEXT, floor INTEGER);
    CREATE TABLE employee (emp_id INTEGER PRIMARY KEY, name TEXT, level INTEGER,
        dept_no INTEGER NOT NULL REFERENCES department(dept_no),
        manager_id INTEGER REFERENCES employee(emp_id));
    CREATE TABLE project (proj_id INTEGER PRIMARY KEY, pname TEXT, budget INTEGER,
        dept_no INTEGER NOT NULL REFERENCES department(dept_no));
    CREATE TABLE works_on (emp_id INTEGER REFERENCES employee(emp_id),
        proj_id INTEGER REFERENCES project(proj_id), hours INTEGER, PRIMARY KEY (emp_id, proj_id));
    CREATE TABLE dependent (emp_id INTEGER REFERENCES employee(emp_id), dep_name TEXT,
        relation TEXT, PRIMARY KEY (emp_id, dep_name));
    CREATE TABLE laptop (asset_tag TEXT PRIMARY KEY, model TEXT,
        emp_id INTEGER UNIQUE REFERENCES employee(emp_id));
    """
    depts = [(i, f"{w} Group", r.randint(1, 9)) for i, w in enumerate(WORDS[:9], 1)]
    emps = []
    for i in range(1, 181):
        emps.append((i, _name(r), r.randint(1, 6), r.randint(1, 9),
                     None if i <= 9 else r.randint(1, min(i - 1, 60))))
    projs = [(i, _title(r), r.randint(10, 900) * 1000, r.randint(1, 9)) for i in range(1, 41)]
    wo = {(e, p) for e in range(1, 181) for p in r.sample(range(1, 41), r.randint(0, 3))}
    deps = {(e, n) for e in r.sample(range(1, 181), 90) for n in r.sample(FIRST, r.randint(1, 3))}
    laps = [(f"LT-{9000 + i}", r.choice(["X1", "M3", "T14"]), e)
            for i, e in enumerate(r.sample(range(1, 181), 150))]
    _write(path, ddl, [("department", depts), ("employee", emps), ("project", projs),
                       ("works_on", [(e, p, r.randint(1, 40)) for e, p in sorted(wo)]),
                       ("dependent", [(e, n, r.choice(["child", "spouse"])) for e, n in sorted(deps)]),
                       ("laptop", laps)])


TOY_DBS = {"university": university, "library": library, "hospital": hospital,
           "ecommerce": ecommerce, "airline": airline, "sports": sports, "company": company}


def make_toy(out_dir: str, seed: int = 411) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for i, (name, fn) in enumerate(TOY_DBS.items()):
        p = os.path.join(out_dir, f"{name}.sqlite")
        fn(p, random.Random(seed + i))
        paths.append(p)
    return paths
