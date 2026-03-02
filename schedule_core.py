#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Band interview scheduler core (CSV -> schedule).

- No-overlap: at most 1 interview per timeslot.
- Prefer clustering same session together.
- Prefer multi-session applicants consecutively (k consecutive slots), if possible.

Designed to work with Google Forms CSV like:
- "지원하고 싶은 세션을 선택해주세요..."
- "면접 가능한 시간에 '모두' 체크해주세요! [11:00 ~ 11:30]" columns
where each cell contains day tokens like "3/7(토), 3/8(일)".
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

TIME_COL_RE = re.compile(r"\[(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})\]")
DAY_TOKEN_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})(?:\([^)]+\))?\s*$")


def infer_year_from_timestamp(df: pd.DataFrame, fallback: int) -> int:
    """Try infer year from '타임스탬프' like '2026. 2. 11 오후 12:10:58'."""
    for col in df.columns:
        if "타임스탬프" in col:
            s = df[col].dropna().astype(str)
            if len(s) == 0:
                break
            m = re.search(r"(\d{4})\.", s.iloc[0])
            if m:
                return int(m.group(1))
    return fallback


def find_session_col(df: pd.DataFrame) -> str:
    for c in df.columns:
        if c.startswith("지원하고 싶은 세션"):
            return c
    raise ValueError("세션 선택 컬럼을 찾지 못했습니다. (예: '지원하고 싶은 세션을 선택해주세요...')")


def find_availability_cols(df: pd.DataFrame) -> List[str]:
    cols = []
    for c in df.columns:
        if "면접 가능한 시간" in c and TIME_COL_RE.search(c):
            cols.append(c)
    if not cols:
        raise ValueError(
            "면접 가능 시간 컬럼을 찾지 못했습니다. "
            "(예: \"면접 가능한 시간에 '모두' 체크해주세요! [11:00 ~ 11:30]\")"
        )
    return cols


def parse_time_range(col_name: str) -> Tuple[int, int, str, str]:
    m = TIME_COL_RE.search(col_name)
    if not m:
        raise ValueError(f"시간 범위를 파싱할 수 없습니다: {col_name}")
    start, end = m.group(1), m.group(2)
    sh, sm = map(int, start.split(":"))
    eh, em = map(int, end.split(":"))
    start_min = sh * 60 + sm
    end_min = (24 * 60 if eh == 24 else eh * 60 + em)
    return start_min, end_min, start, end


def clean_session_token(token: str) -> str:
    token = re.sub(r"^[^\w가-힣]+", "", token).strip()
    return token


def parse_sessions(cell) -> List[str]:
    if pd.isna(cell):
        return []
    parts = [p.strip() for p in str(cell).split(",")]
    out = []
    for p in parts:
        p2 = clean_session_token(p)
        if p2:
            out.append(p2)
    return out


def parse_day_tokens(cell) -> List[str]:
    """
    셀 값 예시:
      "3/7(토), 3/8(일)"
      "3/6(금)"
    """
    if pd.isna(cell):
        return []
    s = str(cell).strip()
    if not s:
        return []
    parts = [p.strip() for p in s.split(",")]
    out = []
    for p in parts:
        m = DAY_TOKEN_RE.match(p)
        if m:
            out.append(p)
    return out


def day_to_date(day_token: str, year: int) -> dt.date:
    m = DAY_TOKEN_RE.match(day_token)
    if not m:
        raise ValueError(f"날짜 토큰을 파싱할 수 없습니다: {day_token}")
    mm, dd = int(m.group(1)), int(m.group(2))
    return dt.date(year, mm, dd)


def sort_day_tokens(day_tokens: List[str], year: int) -> List[str]:
    return sorted(set(day_tokens), key=lambda x: day_to_date(x, year))


@dataclass(frozen=True)
class SlotDef:
    col: str
    start_min: int
    end_min: int
    start_label: str
    end_label: str


@dataclass(frozen=True)
class Slot:
    slot_id: Tuple[str, int]  # (date_iso, slot_idx)
    day_str: str
    start_dt: dt.datetime
    end_dt: dt.datetime
    start_label: str
    end_label: str


@dataclass
class Candidate:
    row_idx: int
    name: str
    student_id: str
    phone: str
    sessions: List[str]
    avail: Set[Tuple[str, int]]
    n_avail: int
    n_sessions: int

    def key(self) -> Tuple[str, str, str]:
        # stable-ish key
        return (self.name.strip(), self.student_id.strip(), self.phone.strip())


def build_slots(df: pd.DataFrame, year: int) -> Tuple[List[SlotDef], List[str], List[Slot]]:
    _ = find_session_col(df)
    avail_cols = find_availability_cols(df)

    slot_defs: List[SlotDef] = []
    for col in avail_cols:
        start_min, end_min, sl, el = parse_time_range(col)
        slot_defs.append(SlotDef(col=col, start_min=start_min, end_min=end_min,
                                 start_label=sl, end_label=el))
    slot_defs.sort(key=lambda s: s.start_min)

    # discover days from responses
    day_tokens: List[str] = []
    for col in avail_cols:
        for v in df[col].dropna().astype(str):
            day_tokens.extend(parse_day_tokens(v))
    day_order = sort_day_tokens(day_tokens, year)

    slots: List[Slot] = []
    for day_str in day_order:
        date = day_to_date(day_str, year)
        for i, sd in enumerate(slot_defs):
            start_dt = dt.datetime.combine(date, dt.time(sd.start_min // 60, sd.start_min % 60))
            end_dt = dt.datetime.combine(date, dt.time(0, 0)) + dt.timedelta(minutes=sd.end_min)
            slots.append(Slot(
                slot_id=(date.isoformat(), i),
                day_str=day_str,
                start_dt=start_dt,
                end_dt=end_dt,
                start_label=sd.start_label,
                end_label=sd.end_label,
            ))
    slots.sort(key=lambda s: s.start_dt)
    return slot_defs, day_order, slots


def build_candidates(df: pd.DataFrame, year: int, slot_defs: List[SlotDef]) -> List[Candidate]:
    session_col = find_session_col(df)
    avail_cols = find_availability_cols(df)

    col_to_slot_idx = {sd.col: i for i, sd in enumerate(slot_defs)}

    candidates: List[Candidate] = []
    for idx, row in df.iterrows():
        sessions = parse_sessions(row.get(session_col))
        if not sessions:
            continue

        name = str(row.get("이름을 적어주세요", "")).strip() or f"지원자{idx}"
        student_id = str(row.get("학번을 적어주세요.", "")).strip()
        phone = str(row.get("전화번호를 적어주세요(010-1234-1234)", "")).strip()

        avail: Set[Tuple[str, int]] = set()
        for col in avail_cols:
            days = parse_day_tokens(row.get(col))
            if not days:
                continue
            slot_idx = col_to_slot_idx[col]
            for d in days:
                date_iso = day_to_date(d, year).isoformat()
                avail.add((date_iso, slot_idx))

        candidates.append(Candidate(
            row_idx=idx,
            name=name,
            student_id=student_id,
            phone=phone,
            sessions=sessions,
            avail=avail,
            n_avail=len(avail),
            n_sessions=len(sessions),
        ))
    return candidates


def make_adjacency(slot_defs: List[SlotDef]) -> Tuple[Dict[int, int], Dict[int, int]]:
    next_idx = {}
    prev_idx = {}
    for i in range(len(slot_defs) - 1):
        if slot_defs[i].end_min == slot_defs[i + 1].start_min:
            next_idx[i] = i + 1
    for i in range(1, len(slot_defs)):
        if slot_defs[i - 1].end_min == slot_defs[i].start_min:
            prev_idx[i] = i - 1
    return next_idx, prev_idx


def schedule_interviews(
    df: pd.DataFrame,
    candidates: List[Candidate],
    slots: List[Slot],
    slot_defs: List[SlotDef],
    locked_schedule: Optional[Dict[Tuple[str, int], Dict]] = None,
    locked_candidate_keys: Optional[Set[Tuple[str, str, str]]] = None,
) -> pd.DataFrame:
    """
    Returns schedule dataframe:
      day, date, start_time, end_time, session, name, student_id, phone, sessions_all, part
    locked_schedule:
      slot_id -> dict with at least {session,name,student_id,phone}
    locked_candidate_keys:
      candidates with these keys will be skipped (already scheduled).
    """
    slot_by_id = {s.slot_id: s for s in slots}
    slot_id_list = [s.slot_id for s in slots]
    slot_order = {sid: i for i, sid in enumerate(slot_id_list)}

    next_idx_map, prev_idx_map = make_adjacency(slot_defs)

    def next_slot(sid: Tuple[str, int]) -> Optional[Tuple[str, int]]:
        date, i = sid
        return (date, next_idx_map[i]) if i in next_idx_map else None

    def prev_slot(sid: Tuple[str, int]) -> Optional[Tuple[str, int]]:
        date, i = sid
        return (date, prev_idx_map[i]) if i in prev_idx_map else None

    # schedule dict: slot_id -> (candidate_key, session, part, name)
    schedule_meta: Dict[Tuple[str, int], Dict] = {}
    used_days: Set[str] = set()

    if locked_schedule:
        for sid, payload in locked_schedule.items():
            schedule_meta[sid] = {
                "session": payload.get("session", ""),
                "name": payload.get("name", ""),
                "student_id": payload.get("student_id", ""),
                "phone": payload.get("phone", ""),
                "sessions_all": payload.get("sessions_all", ""),
                "part": int(payload.get("part", 1)) if str(payload.get("part", "")).strip() else 1,
                "locked": True,
                "cand_key": payload.get("cand_key"),
            }
            used_days.add(sid[0])

    locked_candidate_keys = locked_candidate_keys or set()

    def placement_cost(slot_id: Tuple[str, int], session: str) -> float:
        i = slot_order[slot_id]
        cost = i * 0.01  # earlier slightly preferred
        day = slot_id[0]
        cost += 0.3 if day not in used_days else 0.0

        # density: encourage packing
        if i - 1 >= 0 and slot_id_list[i - 1] in schedule_meta:
            cost -= 0.2
        if i + 1 < len(slot_id_list) and slot_id_list[i + 1] in schedule_meta:
            cost -= 0.2

        # session clustering
        for n in (prev_slot(slot_id), next_slot(slot_id)):
            if n and n in schedule_meta:
                n_session = schedule_meta[n].get("session", "")
                if n_session == session:
                    cost -= 0.4
                else:
                    cost += 0.15
        return cost

    def consecutive_chain(st: Tuple[str, int], k: int) -> Optional[List[Tuple[str, int]]]:
        chain = [st]
        cur = st
        for _ in range(k - 1):
            nxt = next_slot(cur)
            if not nxt:
                return None
            chain.append(nxt)
            cur = nxt
        return chain

    def chain_available(c: Candidate, chain: List[Tuple[str, int]]) -> bool:
        return all((sid in c.avail) for sid in chain) and all((sid not in schedule_meta) for sid in chain)

    def chain_cost(chain: List[Tuple[str, int]], sessions: List[str]) -> float:
        cost = 0.5 if chain[0][0] not in used_days else 0.0
        for sid, ss in zip(chain, sessions):
            cost += placement_cost(sid, ss)
        return cost

    # sort candidates by tightness, multi-session first if similarly tight
    cand_sorted = sorted(
        [c for c in candidates if c.key() not in locked_candidate_keys],
        key=lambda c: (c.n_avail, -c.n_sessions)
    )

    for c in cand_sorted:
        k = c.n_sessions
        sessions = c.sessions[:]

        if k >= 2:
            # try k consecutive slots
            possible_starts = []
            for sid in c.avail:
                ch = consecutive_chain(sid, k)
                if not ch:
                    continue
                if chain_available(c, ch):
                    possible_starts.append(ch)
            best_chain = None
            best_cost = None
            for ch in possible_starts:
                cost = chain_cost(ch, sessions)
                if best_cost is None or cost < best_cost:
                    best_cost = cost
                    best_chain = ch

            if best_chain is not None:
                for part, (sid, ss) in enumerate(zip(best_chain, sessions), start=1):
                    schedule_meta[sid] = {
                        "session": ss,
                        "name": c.name,
                        "student_id": c.student_id,
                        "phone": c.phone,
                        "sessions_all": ",".join(c.sessions),
                        "part": part,
                        "locked": False,
                        "cand_key": c.key(),
                    }
                    used_days.add(sid[0])
                continue

            # fallback: split, but keep close (minimize distance)
            # for k=2, brute-force pair; for k>2, greedy pick with distance penalty
            chosen: List[Tuple[str, int]] = []
            remaining = set([sid for sid in c.avail if sid not in schedule_meta])

            for part, ss in enumerate(sessions, start=1):
                best = None
                for sid in remaining:
                    cost = placement_cost(sid, ss)
                    # distance penalty to already chosen
                    if chosen:
                        cost += min(abs(slot_order[sid] - slot_order[x]) for x in chosen) * 0.05
                    if best is None or cost < best[0]:
                        best = (cost, sid)
                if best is None:
                    raise RuntimeError(f"{c.name} 배정 실패(가능한 슬롯이 부족합니다).")
                _, sid = best
                chosen.append(sid)
                remaining.remove(sid)

            # write
            chosen_sorted = sorted(chosen, key=lambda x: slot_order[x])
            # keep part order as given by sessions, not chronological
            for part, (sid, ss) in enumerate(zip(chosen_sorted, sessions), start=1):
                schedule_meta[sid] = {
                    "session": ss,
                    "name": c.name,
                    "student_id": c.student_id,
                    "phone": c.phone,
                    "sessions_all": ",".join(c.sessions),
                    "part": part,
                    "locked": False,
                    "cand_key": c.key(),
                }
                used_days.add(sid[0])
            continue

        # single session
        ss = sessions[0]
        best = None
        for sid in c.avail:
            if sid in schedule_meta:
                continue
            cost = placement_cost(sid, ss)
            if best is None or cost < best[0]:
                best = (cost, sid)
        if best is None:
            raise RuntimeError(f"{c.name} 배정 실패(가능한 슬롯이 부족합니다).")
        _, sid = best
        schedule_meta[sid] = {
            "session": ss,
            "name": c.name,
            "student_id": c.student_id,
            "phone": c.phone,
            "sessions_all": ",".join(c.sessions),
            "part": 1,
            "locked": False,
            "cand_key": c.key(),
        }
        used_days.add(sid[0])

    # build DF
    rows = []
    for sid, payload in schedule_meta.items():
        s = slot_by_id[sid]
        rows.append({
            "day": s.day_str,
            "date": s.start_dt.date().isoformat(),
            "start_time": s.start_label,
            "end_time": s.end_label,
            "session": payload.get("session", ""),
            "name": payload.get("name", ""),
            "student_id": payload.get("student_id", ""),
            "phone": payload.get("phone", ""),
            "sessions_all": payload.get("sessions_all", ""),
            "part": payload.get("part", 1),
            "locked": payload.get("locked", False),
        })
    out = pd.DataFrame(rows).sort_values(["date", "start_time", "end_time", "session", "name"]).reset_index(drop=True)
    return out


def parse_locked_schedule(
    lock_df: pd.DataFrame,
    slot_defs: List[SlotDef],
) -> Tuple[Dict[Tuple[str, int], Dict], Set[Tuple[str, str, str]]]:
    """
    Parse an existing schedule (xlsx/csv) into locked_schedule dict and locked_candidate_keys set.

    lock_df should have at least: date, start_time, end_time, session, name, student_id, phone
    (extra columns ignored).
    """
    # map (start_label,end_label) -> slot_idx
    time_to_idx = {(sd.start_label, sd.end_label): i for i, sd in enumerate(slot_defs)}

    required = {"date", "start_time", "end_time", "session", "name"}
    missing = required - set(lock_df.columns)
    if missing:
        raise ValueError(f"기존 시간표 파일에 필요한 컬럼이 없습니다: {sorted(missing)}")

    locked_schedule: Dict[Tuple[str, int], Dict] = {}
    locked_candidate_keys: Set[Tuple[str, str, str]] = set()

    for _, r in lock_df.iterrows():
        date = str(r.get("date", "")).strip()
        st = str(r.get("start_time", "")).strip()
        et = str(r.get("end_time", "")).strip()
        if not date or not st or not et:
            continue
        slot_idx = time_to_idx.get((st, et))
        if slot_idx is None:
            # accept formats like "11:00–11:30" in start_time
            # (best-effort fallback)
            if "–" in st and not et:
                try:
                    a, b = [x.strip() for x in st.split("–", 1)]
                    slot_idx = time_to_idx.get((a, b))
                    st, et = a, b
                except Exception:
                    slot_idx = None
        if slot_idx is None:
            raise ValueError(f"기존 시간표의 시간({st}~{et})이 CSV의 슬롯 정의와 맞지 않습니다.")

        sid = (date, slot_idx)
        name = str(r.get("name", "")).strip()
        student_id = str(r.get("student_id", "")).strip()
        phone = str(r.get("phone", "")).strip()
        cand_key = (name, student_id, phone)
        locked_candidate_keys.add(cand_key)

        locked_schedule[sid] = {
            "session": str(r.get("session", "")).strip(),
            "name": name,
            "student_id": student_id,
            "phone": phone,
            "sessions_all": str(r.get("sessions_all", "")).strip(),
            "part": r.get("part", 1),
            "cand_key": cand_key,
        }

    return locked_schedule, locked_candidate_keys


def schedule_from_csv(
    csv_bytes: bytes,
    year: Optional[int] = None,
    lock_schedule_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    df = pd.read_csv(pd.io.common.BytesIO(csv_bytes))
    y = year or infer_year_from_timestamp(df, fallback=dt.date.today().year)

    slot_defs, _, slots = build_slots(df, year=y)
    candidates = build_candidates(df, year=y, slot_defs=slot_defs)

    locked_schedule = None
    locked_keys = None
    if lock_schedule_df is not None and len(lock_schedule_df) > 0:
        locked_schedule, locked_keys = parse_locked_schedule(lock_schedule_df, slot_defs)

    out = schedule_interviews(df, candidates, slots, slot_defs, locked_schedule=locked_schedule, locked_candidate_keys=locked_keys)
    return out


def pivot_timetable(schedule_df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns a grid-like timetable.
    Rows: time (start-end)
    Cols: date(day)
    Cell: "세션 | 이름 | 전화"
    """
    if schedule_df.empty:
        return schedule_df

    df = schedule_df.copy()
    df["slot"] = df["start_time"].astype(str) + "–" + df["end_time"].astype(str)
    df["col"] = df["day"].astype(str) + "\n" + df["date"].astype(str)

    def cell(r):
        phone = str(r.get("phone", "")).strip()
        base = f"{r.get('session','')} | {r.get('name','')}"
        return base + (f" | {phone}" if phone else "")

    df["cell"] = df.apply(cell, axis=1)
    # If duplicates happen, join them with newline (shouldn't in valid schedule)
    g = df.groupby(["slot", "col"])["cell"].apply(lambda x: "\n".join(x)).reset_index()
    grid = g.pivot(index="slot", columns="col", values="cell").sort_index()
    grid = grid.fillna("")
    return grid
