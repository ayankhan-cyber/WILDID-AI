"""Reports built only from recorded data. CSV via pandas, PDF via fpdf2."""
from datetime import datetime

import pandas as pd

from src import profile_db as db


def _df(rows):
    return pd.DataFrame(rows) if rows else pd.DataFrame()


def build_summary(start_iso, end_iso, path=None):
    s = _df(db.search_sightings(since=start_iso, until=end_iso, limit=100000, path=path))
    cams = _df(db.list_cameras(path))
    out = {"period": (start_iso, end_iso), "n_sightings": len(s)}
    if s.empty:
        for k in ("daily", "species", "camera_perf", "tiger_history", "verification"):
            out[k] = pd.DataFrame()
        return out
    s["date"] = s["timestamp"].str[:10]
    out["daily"] = s.groupby("date").size().rename("detections").reset_index()
    out["species"] = s.groupby(s["species"].fillna("Unknown")).size().rename("detections").reset_index().sort_values("detections", ascending=False)
    perf = s[s["camera_id"].notna()].groupby("camera_id").agg(sightings=("id", "count"), last_seen=("timestamp", "max")).reset_index()
    if not cams.empty:
        perf = cams[["camera_id", "name", "status", "last_checked"]].merge(perf, on="camera_id", how="left")
        perf["sightings"] = perf["sightings"].fillna(0).astype(int)
    out["camera_perf"] = perf
    t = s[s["species"].eq("Tiger") & ~s["tiger_id"].isin(["UNKNOWN", "UNIDENTIFIED"]) & s["tiger_id"].notna()]
    out["tiger_history"] = (t.groupby("tiger_id").agg(sightings=("id", "count"), first_seen=("timestamp", "min"), last_seen=("timestamp", "max"),
                                                     verified=("verification_status", lambda x: int((x == "verified").sum()))).reset_index()
                            if not t.empty else pd.DataFrame())
    out["verification"] = s.groupby(s["verification_status"].fillna("unverified")).size().rename("sightings").reset_index()
    return out


def to_pdf(summary, title="WildID-AI wildlife report") -> bytes:
    from fpdf import FPDF

    def latin(x):
        return str(x).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16); pdf.cell(0, 10, latin(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, latin(f"Period: {summary['period'][0][:10]} to {summary['period'][1][:10]}   Generated: {datetime.now():%Y-%m-%d %H:%M}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, latin(f"Recorded sightings: {summary['n_sightings']}. Figures come only from stored records; automatic identities are not confirmed unless marked verified."),
             new_x="LMARGIN", new_y="NEXT")
    for key, heading in (("species", "Detections by species"), ("daily", "Detections per day"),
                         ("camera_perf", "Camera performance"), ("tiger_history", "Tiger sighting history"), ("verification", "Identity verification")):
        df = summary.get(key)
        pdf.ln(4); pdf.set_font("Helvetica", "B", 12); pdf.cell(0, 8, heading, new_x="LMARGIN", new_y="NEXT"); pdf.set_font("Helvetica", "", 9)
        if df is None or df.empty:
            pdf.cell(0, 6, "No data in this period.", new_x="LMARGIN", new_y="NEXT"); continue
        cols = list(df.columns)
        w = 190 / len(cols)
        for c in cols:
            pdf.cell(w, 6, latin(c)[:22], border=1)
        pdf.ln()
        for _, row in df.head(60).iterrows():
            for c in cols:
                v = row[c]
                pdf.cell(w, 6, latin("" if pd.isna(v) else v)[:22], border=1)
            pdf.ln()
    return bytes(pdf.output())
