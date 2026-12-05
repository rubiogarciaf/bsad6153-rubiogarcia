"""Bounded chatbot access to the same cohort queries used by the dashboard."""

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import os
import re

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


@contextmanager
def reader():
    url = os.getenv("APP_DATABASE_URL", "")
    if not url:
        raise RuntimeError("Reader configuration unavailable")
    username = conninfo_to_dict(url).get("user", "")
    if username != "app_reader" and not username.startswith("app_reader."):
        raise RuntimeError("Reader role required")
    with psycopg.connect(
        url, connect_timeout=10, sslmode="require", row_factory=dict_row,
        options="-c default_transaction_read_only=on -c statement_timeout=15000",
    ) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        identity = conn.execute("SELECT session_user, current_user").fetchone()
        if identity != {"session_user": "app_reader", "current_user": "app_reader"}:
            raise RuntimeError("Unexpected database role")
        yield conn


def get_dataset_scope():
    """Coverage, not proof of successful sync or latest published game patch."""
    with reader() as conn:
        return conn.execute("""
            select patch, count(*) as matches, min(game_start) as earliest_game,
                   max(game_start) as latest_game, max(first_seen_at) as latest_match_load,
                   (select max(snapshot_at) from public.ladder_snapshots) as latest_snapshot,
                   (select min(snapshot_at) from public.ladder_snapshots) as earliest_snapshot
            from public.matches group by patch
            order by max(game_start) desc, patch limit 20
        """).fetchall()


def bounded_integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Integer outside allowed range")


def statistics(query_id, *, patch=None, snapshot_at=None, limit=10, min_picks=30,
               min_matchups=10):
    bounded_integer(limit, 1, 20)
    bounded_integer(min_picks, 1, 1000)
    bounded_integer(min_matchups, 1, 1000)
    if patch is not None and (not isinstance(patch, str) or not re.fullmatch(r"\d{1,3}\.\d{1,3}", patch)):
        raise ValueError("Expected a major.minor patch")
    if snapshot_at is not None:
        if not isinstance(snapshot_at, str) or len(snapshot_at) > 40:
            raise ValueError("Expected an ISO timestamp")
        snapshot_at = datetime.fromisoformat(snapshot_at.replace("Z", "+00:00"))
        if snapshot_at.tzinfo is None:
            raise ValueError("Snapshot must include a timezone")
    # Query IDs come only from the Python wrappers, never SQL supplied by a model.
    source = (Path(__file__).resolve().parents[1] / "db" / "queries.sql").read_text(encoding="utf-8-sig")
    queries = dict(re.findall(r"-- QUERY (Q\d+)\s*\n(.*?)(?=-- QUERY Q\d+|\Z)", source, re.S))
    with reader() as conn:
        if snapshot_at is None:
            # Explicit historical patches select a snapshot with matching evidence.
            row = conn.execute("""
                select max(s.snapshot_at) as snapshot_at from public.ladder_snapshots s
                where exists (
                    select 1 from public.participants p join public.matches m using (match_id)
                    where p.puuid=s.puuid and (%s::text is null or m.patch=%s)
                      and m.game_start >= s.snapshot_at-interval '24 hours'
                      and m.game_start < s.snapshot_at)
            """, (patch, patch)).fetchone()
            snapshot_at = row["snapshot_at"]
        if snapshot_at is None:
            return []
        if patch is None:
            row = conn.execute("""
                select m.patch from public.matches m
                where m.game_start >= %s::timestamptz-interval '24 hours' and m.game_start < %s
                  and exists (select 1 from public.participants p
                    join public.ladder_snapshots s on s.puuid=p.puuid and s.snapshot_at=%s
                    where p.match_id=m.match_id)
                order by m.game_start desc, m.match_id limit 1
            """, (snapshot_at, snapshot_at, snapshot_at)).fetchone()
            if not row:
                return []
            patch = row["patch"]
        params = dict(snapshot_at=snapshot_at, patch=patch, top_n=limit,
                      min_picks=min_picks, min_matchups=min_matchups)
        # Explanatory comments contain percent signs, which psycopg otherwise
        # interprets as parameter markers even though PostgreSQL ignores them.
        sql = re.sub(r"--[^\n]*", "", queries[query_id])
        rows = conn.execute(sql, params).fetchmany(20)
        # Return the actual resolved scope, including when callers use defaults.
        return [dict(row, patch=patch, snapshot_at=snapshot_at,
                     window_hours=24, selected_player_observations=True) for row in rows]


def get_champion_statistics(metric="most_picked", patch=None, snapshot_at=None,
                            limit=10, min_picks=30):
    queries = {"most_picked": "Q2", "role_leaders": "Q1", "by_tier": "Q3",
               "short_game_sensitivity": "Q5"}
    if metric not in queries:
        raise ValueError("Unknown statistic")
    return statistics(queries[metric], patch=patch, snapshot_at=snapshot_at,
                      limit=limit, min_picks=min_picks)


def get_matchups(patch=None, snapshot_at=None, limit=10, min_matchups=10):
    return statistics("Q4", patch=patch, snapshot_at=snapshot_at,
                      limit=limit, min_matchups=min_matchups)


SCOPE_PROPERTIES = {
    "patch": {"type": "string", "description": "Exact major.minor patch, e.g. 16.23. Omit to use the latest available in the selected snapshot."},
    "snapshot_at": {"type": "string", "description": "Exact collected snapshot ISO timestamp with timezone from dataset coverage. Omit for latest matching snapshot. Never substitute for an unavailable requested time."},
    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
}


def schema(name, description, properties):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "additionalProperties": False}}}


EXTRA_TOOLS = [
    schema("get_dataset_scope", "Check stored patches, game-date coverage and snapshot range before answering statistics or historical questions. At most 20 patches; no bans, player identities or sync-run status are stored.", {}),
    schema("get_champion_statistics", "Read dashboard statistics: most_picked includes pick shares and win rates; role_leaders gives highest eligible observed win rate per role; by_tier gives top three picks per tier; short_game_sensitivity compares ranks with games under 300 seconds excluded. Selected NA high-tier player observations in a fixed 24-hour snapshot window, not all games. Default min_picks=30 applies to role leaders and sensitivity; by_tier reports a count-screen flag; most_picked has no minimum. No bans or individual predictions.",
           dict(SCOPE_PROPERTIES, metric={"type": "string", "enum": ["most_picked", "role_leaders", "by_tier", "short_game_sensitivity"]},
                min_picks={"type": "integer", "minimum": 1, "maximum": 1000})),
    schema("get_matchups", "Most-observed same-role champion/opponent matchups and observed win rates in the same dashboard cohort. min_matchups only flags a count screen; rows below it are still returned. No prediction of an individual's outcome.",
           dict(SCOPE_PROPERTIES, min_matchups={"type": "integer", "minimum": 1, "maximum": 1000})),
]

EXTRA_FUNCTIONS = {f.__name__: f for f in
                   (get_dataset_scope, get_champion_statistics, get_matchups)}
