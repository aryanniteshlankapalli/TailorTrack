# ============================================================
#   TailorTrack GUI v2 — Modern Glassy Interface
#   Course  : MGT-173 Introduction to Programming
#   Install : pip install customtkinter
#   Run     : python tailortrack_v2.py
# ============================================================

import customtkinter as ctk
import os
import json
import queue
import ssl
import threading
import urllib.error
import urllib.request
from datetime import datetime

# ── File names ──
CUSTOMERS_FILE = "customers.txt"
ORDERS_FILE    = "orders.txt"
PAYMENTS_FILE  = "payments.txt"
MEASUREMENTS_FILE = "measurements.txt"
DELIVERIES_FILE   = "deliveries.txt"

# ── Delivery pipeline ──
ORDER_STATUSES  = ["Pending", "Stitching", "Ready", "Out for Delivery", "Delivered"]
LEGACY_STATUS   = {"In Progress": "Stitching"}   # old records are read as "Stitching"

# ── Measurements ──
MEAS_FIELDS = ["Neck", "Chest", "Waist", "Hip", "Shoulder", "Sleeve", "Length", "Inseam"]
GARMENTS    = ["Shirt / Kameez", "Trouser / Shalwar", "Suit / Blazer",
               "Kurta", "Lehnga / Dress", "Waistcoat", "Other"]

# ── AI chatbot providers (model names can be changed in the app) ──
PROVIDERS = {
    "Claude (Anthropic)": {"model": "claude-sonnet-5-5", "env": "ANTHROPIC_API_KEY"},
    "OpenAI":             {"model": "gpt-4o-mini",       "env": "OPENAI_API_KEY"},
    "Gemini (Google)":    {"model": "gemini-2.5-flash",  "env": "GEMINI_API_KEY"},
}

# ── Theme ──
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ── Color Palette ──
BG       = "#06080f"   # deep black
SB       = "#080c17"   # sidebar
CARD     = "#0c1220"   # card surface
CARD2    = "#101828"   # slightly lighter card
GLOW     = "#0a84ff"   # bright cyan-blue
GLOW2    = "#0055cc"   # deeper blue
CYAN     = "#00c8ff"   # cyan highlight
BORDER   = "#1a2540"   # subtle border
TEXT     = "#e8f0ff"   # primary text
MUTED    = "#4a6080"   # muted text
DIM      = "#1e2d45"   # dim elements
SUCCESS  = "#00d68f"   # green
DANGER   = "#ff4d6a"   # red
WARN     = "#ffb830"   # amber

# ─────────────────────────────────────────────
#  FILE HELPERS
# ─────────────────────────────────────────────

def save_data(filename, data):
    file = open(filename, "w")
    for line in data:
        file.write(line + "\n")
    file.close()

def load_data(filename):
    if not os.path.exists(filename):
        return []
    file  = open(filename, "r")
    lines = file.read().splitlines()
    file.close()
    return [line for line in lines if line.strip() != ""]

def next_id(filename, prefix):
    # uses the highest existing number, so IDs stay unique after deletions
    nums = []
    for line in load_data(filename):
        code = line.split("|")[0]
        if code.startswith(prefix) and code[len(prefix):].isdigit():
            nums.append(int(code[len(prefix):]))
    return f"{prefix}{(max(nums) if nums else 0) + 1:03d}"

def norm_status(s):
    return LEGACY_STATUS.get(s, s)

def clean(text):
    return text.replace("|", "/").strip()

def parse_date(s):
    try:
        return datetime.strptime(s.strip(), "%d/%m/%Y")
    except ValueError:
        return None

def customer_names():
    names = {}
    for line in load_data(CUSTOMERS_FILE):
        p = line.split("|")
        if len(p) >= 2:
            names[p[0]] = p[1]
    return names

def log_delivery(oid, status, note=""):
    did  = next_id(DELIVERIES_FILE, "D")
    data = load_data(DELIVERIES_FILE)
    data.append("|".join([did, oid, status,
                          datetime.now().strftime("%d/%m/%Y %H:%M"),
                          clean(note) or "-"]))
    save_data(DELIVERIES_FILE, data)

def set_order_status(oid, status, note=""):
    """Updates the order's status and records it in the delivery history."""
    data = load_data(ORDERS_FILE)
    for i, line in enumerate(data):
        pts = line.split("|")
        if pts[0] == oid and len(pts) >= 5:
            pts[4]  = status
            data[i] = "|".join(pts)
            save_data(ORDERS_FILE, data)
            log_delivery(oid, status, note)
            return True
    return False

def order_status(oid):
    for line in load_data(ORDERS_FILE):
        pts = line.split("|")
        if pts[0] == oid and len(pts) >= 5:
            return norm_status(pts[4])
    return None

# ─────────────────────────────────────────────
#  AI CHATBOT HELPERS
# ─────────────────────────────────────────────

def _post_json(url, headers, body, timeout=60):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST")
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        try:
            err = json.loads(detail).get("error", detail)
            detail = err.get("message", detail) if isinstance(err, dict) else err
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"API error {e.code}: {detail}")
    except urllib.error.URLError as e:
        reason = str(e.reason)
        if "CERTIFICATE_VERIFY_FAILED" in reason:
            raise RuntimeError("SSL certificate error. Fix: run  pip install certifi  "
                               "in your .venv, then restart the app.")
        raise RuntimeError(f"Network error: {reason}")

def call_llm(provider, model, key, system, history):
    if provider.startswith("Claude"):
        data = _post_json(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": key, "anthropic-version": "2023-06-01"},
            {"model": model, "max_tokens": 1024,
             "system": system, "messages": history})
        return "".join(b.get("text", "") for b in data.get("content", [])
                       if b.get("type") == "text").strip()
    if provider.startswith("OpenAI"):
        data = _post_json(
            "https://api.openai.com/v1/chat/completions",
            {"Authorization": f"Bearer {key}"},
            {"model": model,
             "messages": [{"role": "system", "content": system}] + history})
        return data["choices"][0]["message"]["content"].strip()
    # Gemini
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in history]
    data = _post_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": key},
        {"system_instruction": {"parts": [{"text": system}]},
         "contents": contents})
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts).strip()

def shop_snapshot():
    names = customer_names()
    out = ["CUSTOMERS (id | name | chest | waist | length, inches):"]
    for line in load_data(CUSTOMERS_FILE):
        p = line.split("|")
        if len(p) >= 2:
            out.append(" | ".join([p[0], p[1]] + p[3:6]))
    out.append("\nORDERS (id | customer | dress | due date | status | advance Rs):")
    for line in load_data(ORDERS_FILE)[-60:]:
        p = line.split("|")
        if len(p) >= 5:
            out.append(f"{p[0]} | {p[1]} {names.get(p[1], '')} | {p[2]} | {p[3]} | "
                       f"{norm_status(p[4])} | {p[5] if len(p) > 5 else '-'}")
    out.append("\nPAYMENTS (id | order | total | paid | remaining | status):")
    out += [l.replace("|", " | ") for l in load_data(PAYMENTS_FILE)[-60:]]
    out.append("\nDETAILED MEASUREMENTS, inches (id | customer | garment | "
               + " | ".join(MEAS_FIELDS) + " | notes | date):")
    out += [l.replace("|", " | ") for l in load_data(MEASUREMENTS_FILE)[-60:]]
    out.append("\nDELIVERY HISTORY (id | order | status | when | note):")
    out += [l.replace("|", " | ") for l in load_data(DELIVERIES_FILE)[-60:]]
    return "\n".join(out)

def build_system_prompt(use_data):
    base = ("You are TailorTrack Assistant, a helpful assistant inside a tailoring shop's "
            "management app. Help the shop owner with orders, deliveries, payments, "
            "measurements and general tailoring advice. Be concise and practical. "
            "Currency is Rs. Measurements are in inches. "
            f"Today is {datetime.now().strftime('%d/%m/%Y')}.")
    if not use_data:
        return base
    return (base + " Answer questions about the shop using ONLY the data below; "
            "if something is not in the data, say so.\n\n" + shop_snapshot())

def dropdown(parent, values, var, w=220, command=None):
    return ctk.CTkOptionMenu(
        parent, values=values, variable=var, width=w, height=40,
        fg_color=CARD2, button_color=GLOW, button_hover_color=GLOW2,
        dropdown_fg_color=CARD2, dropdown_hover_color=DIM,
        font=("Segoe UI", 13), text_color=TEXT, command=command)

# ─────────────────────────────────────────────
#  WIDGET HELPERS
# ─────────────────────────────────────────────

def heading(parent, text, size=26):
    return ctk.CTkLabel(parent, text=text,
                        font=("Segoe UI", size, "bold"),
                        text_color=TEXT)

def subheading(parent, text):
    return ctk.CTkLabel(parent, text=text,
                        font=("Segoe UI", 12),
                        text_color=MUTED)

def label(parent, text, size=13, color=None):
    return ctk.CTkLabel(parent, text=text,
                        font=("Segoe UI", size),
                        text_color=color or TEXT)

def entry(parent, ph="", w=0):
    kwargs = dict(
        placeholder_text=ph, height=40,
        corner_radius=10, border_width=1,
        border_color=BORDER, fg_color=CARD2,
        text_color=TEXT, placeholder_text_color=MUTED,
        font=("Segoe UI", 13)
    )
    if w: kwargs["width"] = w
    return ctk.CTkEntry(parent, **kwargs)

def button(parent, text, cmd, color=None, w=140, icon=""):
    return ctk.CTkButton(
        parent, text=icon+text, command=cmd,
        fg_color=color or GLOW, hover_color=GLOW2,
        height=40, corner_radius=10,
        font=("Segoe UI", 13, "bold"), width=w,
        border_spacing=10
    )

def ghost_button(parent, text, cmd, w=120):
    return ctk.CTkButton(
        parent, text=text, command=cmd,
        fg_color="transparent", hover_color=DIM,
        border_width=1, border_color=BORDER,
        height=40, corner_radius=10,
        font=("Segoe UI", 13), width=w,
        text_color=TEXT
    )

def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=CARD,
                        corner_radius=16,
                        border_width=1,
                        border_color=BORDER, **kw)

def divider(parent):
    ctk.CTkFrame(parent, height=1,
                 fg_color=BORDER).pack(fill="x", padx=24, pady=10)

def table_box(parent, h=240):
    return ctk.CTkTextbox(
        parent, height=h, corner_radius=10,
        font=("Consolas", 12),
        fg_color="#05080f",
        text_color=CYAN,
        border_color=BORDER, border_width=1,
        scrollbar_button_color=GLOW2,
        wrap="none"
    )

def fill_table(box, rows, headers=None, w=20):
    box.configure(state="normal")
    box.delete("1.0", "end")
    if not rows:
        box.insert("end", "  No records found.")
        box.configure(state="disabled")
        return
    def cell(x):
        x = str(x)
        return (x[:w - 2] + "…" if len(x) >= w else x).ljust(w)
    if headers:
        box.insert("end", "  " + "".join(cell(h) for h in headers) + "\n")
        box.insert("end", "  " + "─" * (w * len(headers)) + "\n")
    for r in rows:
        box.insert("end", "  " + "".join(cell(x) for x in r) + "\n")
    box.configure(state="disabled")

def msg(lbl, text, ok=True):
    lbl.configure(
        text=("✓  " if ok else "✗  ") + text,
        text_color=SUCCESS if ok else DANGER
    )

def tabs(parent):
    return ctk.CTkTabview(
        parent,
        fg_color=CARD,
        segmented_button_fg_color=SB,
        segmented_button_selected_color=GLOW,
        segmented_button_selected_hover_color=GLOW2,
        segmented_button_unselected_color=SB,
        segmented_button_unselected_hover_color=DIM,
        text_color=TEXT,
        corner_radius=16,
        border_width=1,
        border_color=BORDER
    )

# ─────────────────────────────────────────────
#  STAT CARD
# ─────────────────────────────────────────────

class StatCard(ctk.CTkFrame):
    def __init__(self, parent, icon, title, color=GLOW, **kw):
        super().__init__(parent, fg_color=CARD, corner_radius=16,
                         border_width=1, border_color=BORDER, **kw)
        # glow bar
        ctk.CTkFrame(self, height=3, fg_color=color,
                     corner_radius=3).pack(fill="x")
        inner = ctk.CTkFrame(self, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=18, pady=(12, 16))

        top = ctk.CTkFrame(inner, fg_color="transparent")
        top.pack(fill="x")

        # icon bubble
        bubble = ctk.CTkFrame(top, width=38, height=38,
                               fg_color=DIM, corner_radius=10)
        bubble.pack(side="left")
        bubble.pack_propagate(False)
        ctk.CTkLabel(bubble, text=icon,
                     font=("Segoe UI", 17)).place(relx=.5, rely=.5, anchor="center")

        ctk.CTkLabel(top, text=title,
                     font=("Segoe UI", 11),
                     text_color=MUTED).pack(side="left", padx=10)

        self.val = ctk.CTkLabel(inner, text="0",
                                font=("Segoe UI", 36, "bold"),
                                text_color=TEXT)
        self.val.pack(anchor="w", pady=(8, 0))

    def set(self, v):
        self.val.configure(text=str(v))

# ─────────────────────────────────────────────
#  BADGE LABEL
# ─────────────────────────────────────────────

STATUS_COLORS = {
    "Pending":     ("#1a2540", WARN),
    "In Progress": ("#0a1a35", GLOW),
    "Stitching":   ("#0a1a35", GLOW),
    "Out for Delivery": ("#0a1a35", CYAN),
    "Ready":       ("#0a2018", SUCCESS),
    "Delivered":   ("#1a1a2a", MUTED),
    "Paid":        ("#0a2018", SUCCESS),
    "Unpaid":      ("#2a0a10", DANGER),
}

# ─────────────────────────────────────────────
#  MAIN APP
# ─────────────────────────────────────────────

class App(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("TailorTrack  ✂")
        self.geometry("1200x720")
        self.minsize(1000, 640)
        self.configure(fg_color=BG)
        self._sidebar()
        self._content()
        self.show("dashboard")

    # ── SIDEBAR ──
    def _sidebar(self):
        sb = ctk.CTkFrame(self, width=230, fg_color=SB, corner_radius=0)
        sb.pack(side="left", fill="y")
        sb.pack_propagate(False)

        # Logo
        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=18, pady=(28, 10))

        icon_box = ctk.CTkFrame(logo, width=46, height=46,
                                 fg_color=GLOW, corner_radius=13)
        icon_box.pack(side="left")
        icon_box.pack_propagate(False)
        ctk.CTkLabel(icon_box, text="✂",
                     font=("Segoe UI", 22),
                     text_color="white").place(relx=.5, rely=.5, anchor="center")

        txt = ctk.CTkFrame(logo, fg_color="transparent")
        txt.pack(side="left", padx=12)
        ctk.CTkLabel(txt, text="TailorTrack",
                     font=("Segoe UI", 17, "bold"),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(txt, text="v2.0  ·  MGT-173",
                     font=("Segoe UI", 10),
                     text_color=MUTED).pack(anchor="w")

        ctk.CTkFrame(sb, height=1, fg_color=BORDER).pack(fill="x", padx=16, pady=(14, 10))
        ctk.CTkLabel(sb, text="MENU",
                     font=("Segoe UI", 10, "bold"),
                     text_color=MUTED).pack(anchor="w", padx=22, pady=(4, 6))

        self.nav = {}
        for key, icon, lbl in [
            ("dashboard", "◈", "Dashboard"),
            ("customers", "👤", "Customers"),
            ("orders",    "📋", "Orders"),
            ("payments",  "💰", "Payments"),
            ("measurements", "📏", "Measurements"),
            ("delivery",  "🚚", "Delivery"),
            ("chatbot",   "🤖", "AI Assistant"),
        ]:
            b = ctk.CTkButton(
                sb, text=f"  {icon}   {lbl}", anchor="w",
                fg_color="transparent", hover_color=DIM,
                text_color=MUTED, font=("Segoe UI", 13),
                height=44, corner_radius=10,
                command=lambda k=key: self.show(k)
            )
            b.pack(fill="x", padx=10, pady=3)
            self.nav[key] = b

        # Footer
        ctk.CTkFrame(sb, height=1, fg_color=BORDER).pack(
            fill="x", padx=16, pady=8, side="bottom")
        ctk.CTkLabel(sb, text="COMSATS University",
                     font=("Segoe UI", 10),
                     text_color="#1a2535").pack(side="bottom", pady=(0, 10))

    # ── CONTENT ──
    def _content(self):
        self.area = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.area.pack(side="right", fill="both", expand=True)
        self.pages = {}
        for n in ["dashboard", "customers", "orders", "payments",
                  "measurements", "delivery", "chatbot"]:
            f = ctk.CTkFrame(self.area, fg_color=BG, corner_radius=0)
            f.place(relwidth=1, relheight=1)
            self.pages[n] = f
        self._dashboard()
        self._customers()
        self._orders()
        self._payments()
        self._measurements()
        self._delivery()
        self._chatbot()

    def show(self, name):
        for k, b in self.nav.items():
            if k == name:
                b.configure(fg_color=DIM, text_color=CYAN)
            else:
                b.configure(fg_color="transparent", text_color=MUTED)
        self.pages[name].lift()
        if name == "dashboard":
            self._refresh_dash()
        elif name == "delivery":
            self._refresh_delivery()

    # ── DASHBOARD ──
    def _dashboard(self):
        p = self.pages["dashboard"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Dashboard").pack(anchor="w")
        subheading(hdr, "Welcome back — here's your business at a glance").pack(anchor="w", pady=(3, 0))
        divider(p)

        # Stat cards
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=30, pady=(0, 20))
        self.sc = {}
        for title, icon, color in [
            ("Customers", "👥", CYAN),
            ("Orders",    "📋", GLOW),
            ("Revenue",   "💵", SUCCESS),
            ("Pending",   "⏳", WARN),
        ]:
            c = StatCard(row, icon, title, color=color)
            c.pack(side="left", expand=True, fill="both", padx=(0, 14))
            self.sc[title] = c

        # Recent orders card
        rc = card(p)
        rc.pack(fill="both", expand=True, padx=30, pady=(0, 26))

        rc_hdr = ctk.CTkFrame(rc, fg_color="transparent")
        rc_hdr.pack(fill="x", padx=20, pady=(16, 6))
        label(rc_hdr, "Recent Orders", size=14).pack(side="left")
        label(rc_hdr, "Last 5", color=MUTED).pack(side="right")
        ctk.CTkFrame(rc, height=1, fg_color=BORDER).pack(fill="x", padx=20, pady=(0, 10))

        self.dash_tbl = table_box(rc, 210)
        self.dash_tbl.pack(fill="both", expand=True, padx=16, pady=(0, 16))

    def _refresh_dash(self):
        custs  = load_data(CUSTOMERS_FILE)
        orders = load_data(ORDERS_FILE)
        pays   = load_data(PAYMENTS_FILE)

        self.sc["Customers"].set(len(custs))
        self.sc["Orders"].set(len(orders))
        rev = sum(float(l.split("|")[3]) for l in pays
                  if len(l.split("|")) > 5 and l.split("|")[5] == "Paid")
        self.sc["Revenue"].set(f"Rs {rev:.0f}")
        pend = sum(1 for l in orders
                   if len(l.split("|")) > 4 and norm_status(l.split("|")[4]) in ["Pending", "Stitching"])
        self.sc["Pending"].set(pend)

        rows = []
        for line in list(reversed(orders))[:5]:
            p = line.split("|")
            if len(p) >= 5:
                rows.append([p[0], p[1], p[2], p[3], norm_status(p[4])])
        fill_table(self.dash_tbl, rows,
                   ["Order ID", "Customer", "Dress Type", "Delivery", "Status"])

    # ── CUSTOMERS ──
    def _customers(self):
        p = self.pages["customers"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Customers").pack(anchor="w")
        subheading(hdr, "Manage client records and body measurements").pack(anchor="w", pady=(3, 0))
        divider(p)

        tb = tabs(p)
        tb.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        tb.add("  ＋  Add  ")
        tb.add("  🔍  Search  ")
        tb.add("  ✏  Update  ")
        tb.add("  🗑  Delete  ")

        # ── Add ──
        af = tb.tab("  ＋  Add  ")
        g  = ctk.CTkFrame(af, fg_color="transparent")
        g.pack(fill="x", padx=10, pady=10)
        g.columnconfigure((0, 1), weight=1)

        self._ce = {}
        flds = [("Name","Full name","Contact","Phone number"),
                ("Chest","inches","Waist","inches"),
                ("Length","inches", None, None)]
        row = 0
        for f1, p1, f2, p2 in flds:
            label(g, f1).grid(row=row, column=0, sticky="w", padx=(10,4), pady=(10,2))
            e1 = entry(g, p1)
            e1.grid(row=row+1, column=0, sticky="ew", padx=(10,4), pady=(0,4))
            self._ce[f1] = e1
            if f2:
                label(g, f2).grid(row=row, column=1, sticky="w", padx=(4,10), pady=(10,2))
                e2 = entry(g, p2)
                e2.grid(row=row+1, column=1, sticky="ew", padx=(4,10), pady=(0,4))
                self._ce[f2] = e2
            row += 2

        self._cmsg = label(af, "", color=SUCCESS)
        self._cmsg.pack(anchor="w", padx=14, pady=(4, 2))

        def add_c():
            name    = self._ce["Name"].get().strip()
            contact = self._ce["Contact"].get().strip()
            chest   = self._ce["Chest"].get().strip()
            waist   = self._ce["Waist"].get().strip()
            length  = self._ce["Length"].get().strip()
            if not name or not contact:
                msg(self._cmsg, "Name and contact are required.", False)
                return
            cid  = next_id(CUSTOMERS_FILE, "C")
            line = "|".join([cid, name, contact, chest, waist, length])
            data = load_data(CUSTOMERS_FILE)
            data.append(line)
            save_data(CUSTOMERS_FILE, data)
            msg(self._cmsg, f"Customer added!  ID: {cid}")
            for e in self._ce.values(): e.delete(0, "end")

        btn_row = ctk.CTkFrame(af, fg_color="transparent")
        btn_row.pack(anchor="w", padx=14, pady=(4, 12))
        button(btn_row, "Save Customer", add_c).pack(side="left", padx=(0, 10))
        ghost_button(btn_row, "Clear", lambda: [e.delete(0,"end") for e in self._ce.values()], w=90).pack(side="left")


        # ── Search ──
        sf = tb.tab("  🔍  Search  ")
        sr = ctk.CTkFrame(sf, fg_color="transparent")
        sr.pack(fill="x", padx=10, pady=(12, 8))
        label(sr, "Search:").pack(side="left", padx=(10, 8))
        se = entry(sr, "Name or ID...")
        se.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self._ctbl = table_box(sf, 280)
        self._ctbl.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        def do_search():
            kw   = se.get().strip().lower()
            data = load_data(CUSTOMERS_FILE)
            rows = []
            for line in data:
                pts = line.split("|")
                if kw == "" or kw in pts[1].lower() or kw == pts[0].lower():
                    rows.append([pts[0], pts[1], pts[2],
                                 (pts[3] if len(pts) > 3 else "-") + '"',
                                 (pts[4] if len(pts) > 4 else "-") + '"',
                                 (pts[5] if len(pts) > 5 else "-") + '"'])
            fill_table(self._ctbl, rows, ["ID","Name","Contact","Chest","Waist","Length"])

        button(sr, "Search", do_search, w=90).pack(side="left")

        # ── Update ──
        uf = tb.tab("  ✏  Update  ")
        ui = ctk.CTkFrame(uf, fg_color="transparent")
        ui.pack(fill="x", padx=10, pady=12)
        label(ui, "Customer ID:").pack(anchor="w", padx=10, pady=(0, 4))
        uid_e = entry(ui, "e.g. C001", w=220)
        uid_e.pack(anchor="w", padx=10, pady=(0, 12))
        self._ue = {}
        for lbl, ph in [("Chest","new (inches)"),("Waist","new (inches)"),("Length","new (inches)")]:
            label(ui, lbl + ":").pack(anchor="w", padx=10, pady=(6, 2))
            e = entry(ui, ph, w=220)
            e.pack(anchor="w", padx=10, pady=(0, 4))
            self._ue[lbl] = e

        self._umsg = label(ui, "", color=SUCCESS)
        self._umsg.pack(anchor="w", padx=10, pady=4)

        def do_upd():
            cid  = uid_e.get().strip().upper()
            data = load_data(CUSTOMERS_FILE)
            for i in range(len(data)):
                pts = data[i].split("|")
                if pts[0] == cid:
                    c = self._ue["Chest"].get().strip()
                    w = self._ue["Waist"].get().strip()
                    l = self._ue["Length"].get().strip()
                    if c: pts[3] = c
                    if w: pts[4] = w
                    if l: pts[5] = l
                    data[i] = "|".join(pts)
                    save_data(CUSTOMERS_FILE, data)
                    msg(self._umsg, "Measurements updated!")
                    return
            msg(self._umsg, "Customer not found.", False)

        button(ui, "Update", do_upd, w=110).pack(anchor="w", padx=10, pady=(4,12))


        # ── Delete Customer ──
        dt = tb.tab("  🗑  Delete  ")
        di = ctk.CTkFrame(dt, fg_color="transparent")
        di.pack(fill="x", padx=10, pady=20)
        label(di, "Enter Customer ID to delete:").pack(anchor="w", padx=10, pady=(0,6))
        del_cid = entry(di, "e.g. C001", w=220)
        del_cid.pack(anchor="w", padx=10, pady=(0,14))
        self._cdelmsg = label(di, "", color=DANGER)
        self._cdelmsg.pack(anchor="w", padx=10, pady=(0,8))

        def del_c():
            cid  = del_cid.get().strip().upper()
            data = load_data(CUSTOMERS_FILE)
            new_data = [l for l in data if l.split("|")[0] != cid]
            if len(new_data) == len(data):
                msg(self._cdelmsg, "Customer not found.", False)
                return
            save_data(CUSTOMERS_FILE, new_data)
            msg(self._cdelmsg, f"Customer {cid} deleted successfully!", True)
            del_cid.delete(0, "end")

        button(di, "Delete Customer", del_c, color=DANGER, w=160).pack(anchor="w", padx=10)

    # ── ORDERS ──
    def _orders(self):
        p = self.pages["orders"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Orders").pack(anchor="w")
        subheading(hdr, "Create and track all stitching orders").pack(anchor="w", pady=(3, 0))
        divider(p)

        tb = tabs(p)
        tb.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        tb.add("  ＋  Create  ")
        tb.add("  📋  View All  ")
        tb.add("  🔄  Status  ")
        tb.add("  ⏳  Pending  ")
        tb.add("  🗑  Delete  ")

        # ── Create ──
        cf = tb.tab("  ＋  Create  ")
        g  = ctk.CTkFrame(cf, fg_color="transparent")
        g.pack(fill="x", padx=10, pady=10)
        g.columnconfigure((0, 1), weight=1)

        self._oe = {}
        oflds = [("Customer ID","e.g. C001","Dress Type","e.g. Shalwar Kameez"),
                 ("Delivery Date","DD/MM/YYYY","Advance (Rs)","0 if none")]
        row = 0
        for f1, p1, f2, p2 in oflds:
            label(g, f1).grid(row=row, column=0, sticky="w", padx=(10,4), pady=(10,2))
            e1 = entry(g, p1)
            e1.grid(row=row+1, column=0, sticky="ew", padx=(10,4), pady=(0,4))
            self._oe[f1] = e1
            label(g, f2).grid(row=row, column=1, sticky="w", padx=(4,10), pady=(10,2))
            e2 = entry(g, p2)
            e2.grid(row=row+1, column=1, sticky="ew", padx=(4,10), pady=(0,4))
            self._oe[f2] = e2
            row += 2

        self._omsg = label(cf, "", color=SUCCESS)
        self._omsg.pack(anchor="w", padx=14, pady=(4,2))

        def do_create():
            cid      = self._oe["Customer ID"].get().strip().upper()
            dress    = self._oe["Dress Type"].get().strip()
            delivery = self._oe["Delivery Date"].get().strip()
            advance  = self._oe["Advance (Rs)"].get().strip() or "0"
            if not cid or not dress or not delivery:
                msg(self._omsg, "All fields are required.", False)
                return
            oid  = next_id(ORDERS_FILE, "O")
            line = "|".join([oid, cid, dress, delivery, "Pending", advance])
            data = load_data(ORDERS_FILE)
            data.append(line)
            save_data(ORDERS_FILE, data)
            log_delivery(oid, "Pending", "Order created")
            msg(self._omsg, f"Order created!  ID: {oid}")
            for e in self._oe.values(): e.delete(0, "end")

        btn_row = ctk.CTkFrame(cf, fg_color="transparent")
        btn_row.pack(anchor="w", padx=14, pady=(4,12))
        button(btn_row, "Create Order", do_create).pack(side="left", padx=(0,10))
        ghost_button(btn_row, "Clear", lambda: [e.delete(0,"end") for e in self._oe.values()], w=90).pack(side="left")


        # ── View All ──
        vf = tb.tab("  📋  View All  ")
        self._otbl = table_box(vf, 300)
        self._otbl.pack(fill="both", expand=True, padx=12, pady=(12,8))

        def do_view():
            data = load_data(ORDERS_FILE)
            rows = []
            for line in reversed(data):
                pts = line.split("|")
                if len(pts) >= 5:
                    rows.append([pts[0], pts[1], pts[2], pts[3], norm_status(pts[4])])
            fill_table(self._otbl, rows,
                       ["Order ID","Customer","Dress Type","Delivery","Status"])

        button(vf, "Refresh", do_view, w=100).pack(anchor="w", padx=12, pady=(0,8))

        # ── Status ──
        sf = tb.tab("  🔄  Status  ")
        si = ctk.CTkFrame(sf, fg_color="transparent")
        si.pack(fill="x", padx=10, pady=12)
        label(si, "Order ID:").pack(anchor="w", padx=10, pady=(0,4))
        s_oid = entry(si, "e.g. O001", w=220)
        s_oid.pack(anchor="w", padx=10, pady=(0,14))
        label(si, "New Status:").pack(anchor="w", padx=10, pady=(0,4))
        svar = ctk.StringVar(value="Pending")
        ctk.CTkOptionMenu(
            si, values=ORDER_STATUSES,
            variable=svar, width=220, height=40,
            fg_color=CARD2, button_color=GLOW,
            button_hover_color=GLOW2,
            dropdown_fg_color=CARD2,
            dropdown_hover_color=DIM,
            font=("Segoe UI", 13), text_color=TEXT
        ).pack(anchor="w", padx=10, pady=(0,14))

        self._smsg = label(si, "", color=SUCCESS)
        self._smsg.pack(anchor="w", padx=10, pady=4)

        def do_status():
            oid  = s_oid.get().strip().upper()
            data = load_data(ORDERS_FILE)
            if set_order_status(oid, svar.get(), "Updated from Orders page"):
                msg(self._smsg, f"Status → {svar.get()}")
            else:
                msg(self._smsg, "Order not found.", False)

        button(si, "Update", do_status, w=110).pack(anchor="w", padx=10, pady=(4,12))

        # ── Pending ──
        pf = tb.tab("  ⏳  Pending  ")
        self._ptbl = table_box(pf, 300)
        self._ptbl.pack(fill="both", expand=True, padx=12, pady=(12,8))

        def do_pend():
            data = load_data(ORDERS_FILE)
            rows = []
            for line in data:
                pts = line.split("|")
                if len(pts) >= 5 and norm_status(pts[4]) in ["Pending","Stitching"]:
                    rows.append([pts[0], pts[1], pts[2], pts[3], norm_status(pts[4])])
            fill_table(self._ptbl, rows,
                       ["Order ID","Customer","Dress Type","Due","Status"])

        button(pf, "Load Pending", do_pend, w=130).pack(anchor="w", padx=12, pady=(0,8))


        # ── Delete Order ──
        odt = tb.tab("  🗑  Delete  ")
        odi = ctk.CTkFrame(odt, fg_color="transparent")
        odi.pack(fill="x", padx=10, pady=20)
        label(odi, "Enter Order ID to delete:").pack(anchor="w", padx=10, pady=(0,6))
        del_oid = entry(odi, "e.g. O001", w=220)
        del_oid.pack(anchor="w", padx=10, pady=(0,14))
        self._odelmsg = label(odi, "", color=DANGER)
        self._odelmsg.pack(anchor="w", padx=10, pady=(0,8))

        def del_o():
            oid  = del_oid.get().strip().upper()
            data = load_data(ORDERS_FILE)
            new_data = [l for l in data if l.split("|")[0] != oid]
            if len(new_data) == len(data):
                msg(self._odelmsg, "Order not found.", False)
                return
            save_data(ORDERS_FILE, new_data)
            msg(self._odelmsg, f"Order {oid} deleted successfully!", True)
            del_oid.delete(0, "end")

        button(odi, "Delete Order", del_o, color=DANGER, w=140).pack(anchor="w", padx=10)

    # ── PAYMENTS ──
    def _payments(self):
        p = self.pages["payments"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Payments").pack(anchor="w")
        subheading(hdr, "Track revenue and outstanding balances").pack(anchor="w", pady=(3, 0))
        divider(p)

        # Summary cards
        sr = ctk.CTkFrame(p, fg_color="transparent")
        sr.pack(fill="x", padx=30, pady=(0, 16))
        self._psc = {}
        for title, icon, color in [
            ("Collected", "💵", SUCCESS),
            ("Outstanding", "⚠️", DANGER),
            ("Partial", "🔄", WARN),
        ]:
            c = StatCard(sr, icon, title, color=color)
            c.pack(side="left", expand=True, fill="both", padx=(0, 14))
            self._psc[title] = c

        tb = tabs(p)
        tb.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        tb.add("  ＋  Add  ")
        tb.add("  🔍  View  ")
        tb.add("  📊  Revenue  ")
        tb.add("  🗑  Delete  ")

        # ── Add ──
        af = tb.tab("  ＋  Add  ")
        ai = ctk.CTkFrame(af, fg_color="transparent")
        ai.pack(fill="x", padx=10, pady=12)
        self._pe = {}
        for lbl, ph in [("Order ID","e.g. O001"),
                         ("Total Bill (Rs)","e.g. 3000"),
                         ("Amount Paid (Rs)","e.g. 2500")]:
            label(ai, lbl).pack(anchor="w", padx=10, pady=(6,2))
            e = entry(ai, ph, w=300)
            e.pack(anchor="w", padx=10, pady=(0,4))
            self._pe[lbl] = e

        self._paymsg = label(ai, "", color=SUCCESS)
        self._paymsg.pack(anchor="w", padx=10, pady=4)

        def do_pay():
            oid   = self._pe["Order ID"].get().strip().upper()
            tot   = self._pe["Total Bill (Rs)"].get().strip()
            paid  = self._pe["Amount Paid (Rs)"].get().strip()
            if not oid or not tot or not paid:
                msg(self._paymsg, "All fields are required.", False)
                return
            tot       = float(tot)
            paid      = float(paid)
            remaining = max(0, tot - paid)
            status    = "Paid" if remaining <= 0 else "Unpaid"
            pid  = next_id(PAYMENTS_FILE, "P")
            line = "|".join([pid, oid, str(tot), str(paid), str(remaining), status])
            data = load_data(PAYMENTS_FILE)
            data.append(line)
            save_data(PAYMENTS_FILE, data)
            msg(self._paymsg,
                f"Saved!   Remaining: Rs {remaining:.0f}   Status: {status}")
            for e in self._pe.values(): e.delete(0,"end")
            self._refresh_pay_summary()

        btn_row = ctk.CTkFrame(af, fg_color="transparent")
        btn_row.pack(anchor="w", padx=10, pady=(4,12))
        button(btn_row, "Record Payment", do_pay).pack(side="left", padx=(0,10))
        ghost_button(btn_row, "Clear", lambda: [e.delete(0,"end") for e in self._pe.values()], w=90).pack(side="left")


        # ── View ──
        vf  = tb.tab("  🔍  View  ")
        vr  = ctk.CTkFrame(vf, fg_color="transparent")
        vr.pack(fill="x", padx=10, pady=(12,8))
        label(vr, "Order ID:").pack(side="left", padx=(10,8))
        vp_oid = entry(vr, "e.g. O001", w=200)
        vp_oid.pack(side="left", padx=(0,8))

        self._vtbl = table_box(vf, 260)
        self._vtbl.pack(fill="both", expand=True, padx=12, pady=(0,8))

        def do_view_pay():
            oid  = vp_oid.get().strip().upper()
            data = load_data(PAYMENTS_FILE)
            rows = []
            for line in data:
                pts = line.split("|")
                if pts[1] == oid:
                    rows.append([pts[0], pts[1],
                                 f"Rs {float(pts[2]):.0f}",
                                 f"Rs {float(pts[3]):.0f}",
                                 f"Rs {float(pts[4]):.0f}",
                                 pts[5]])
            fill_table(self._vtbl, rows,
                       ["Pay ID","Order","Total","Paid","Remaining","Status"])

        button(vr, "Search", do_view_pay, w=90).pack(side="left")

        # ── Revenue ──
        rf = tb.tab("  📊  Revenue  ")
        self._rtbl = table_box(rf, 200)
        self._rtbl.pack(fill="x", padx=12, pady=(12,8))

        def do_rev():
            data = load_data(PAYMENTS_FILE)
            if not data:
                fill_table(self._rtbl, [])
                return
            billed = received = pending = 0
            for line in data:
                pts      = line.split("|")
                billed   += float(pts[2])
                received += float(pts[3])
                pending  += float(pts[4])
            fill_table(self._rtbl,
                       [["Total Billed",   f"Rs {billed:.2f}"],
                        ["Total Received", f"Rs {received:.2f}"],
                        ["Total Pending",  f"Rs {pending:.2f}"]],
                       ["Category", "Amount"])
            self._refresh_pay_summary()

        button(rf, "Calculate", do_rev, w=110).pack(anchor="w", padx=12, pady=(0,8))
        self._refresh_pay_summary()


        # ── Delete Payment ──
        pdt = tb.tab("  🗑  Delete  ")
        pdi = ctk.CTkFrame(pdt, fg_color="transparent")
        pdi.pack(fill="x", padx=10, pady=20)
        label(pdi, "Enter Payment ID to delete:").pack(anchor="w", padx=10, pady=(0,6))
        del_pid = entry(pdi, "e.g. P001", w=220)
        del_pid.pack(anchor="w", padx=10, pady=(0,14))
        self._pdelmsg = label(pdi, "", color=DANGER)
        self._pdelmsg.pack(anchor="w", padx=10, pady=(0,8))

        def del_p():
            pid  = del_pid.get().strip().upper()
            data = load_data(PAYMENTS_FILE)
            new_data = [l for l in data if l.split("|")[0] != pid]
            if len(new_data) == len(data):
                msg(self._pdelmsg, "Payment not found.", False)
                return
            save_data(PAYMENTS_FILE, new_data)
            msg(self._pdelmsg, f"Payment {pid} deleted successfully!", True)
            del_pid.delete(0, "end")
            self._refresh_pay_summary()

        button(pdi, "Delete Payment", del_p, color=DANGER, w=150).pack(anchor="w", padx=10)

    def _refresh_pay_summary(self):
        data = load_data(PAYMENTS_FILE)
        collected = partial = outstanding = 0
        for line in data:
            pts = line.split("|")
            if len(pts) < 6: continue
            if pts[5] == "Paid":   collected   += float(pts[3])
            elif pts[5] == "Unpaid": outstanding += float(pts[4])
            else:                  partial     += float(pts[4])
        self._psc["Collected"].set(f"Rs {collected:.0f}")
        self._psc["Outstanding"].set(f"Rs {outstanding:.0f}")
        self._psc["Partial"].set(f"Rs {partial:.0f}")

    # ── MEASUREMENTS ──
    def _measurements(self):
        p = self.pages["measurements"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Measurements").pack(anchor="w")
        subheading(hdr, "Detailed body measurements per customer and garment (inches)").pack(anchor="w", pady=(3, 0))
        divider(p)

        tb = tabs(p)
        tb.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        tb.add("  ＋  Add  ")
        tb.add("  📏  Table  ")
        tb.add("  🗑  Delete  ")

        # ── Add ──
        af = tb.tab("  ＋  Add  ")
        g  = ctk.CTkFrame(af, fg_color="transparent")
        g.pack(fill="x", padx=10, pady=6)
        g.columnconfigure((0, 1, 2, 3), weight=1)

        label(g, "Customer ID").grid(row=0, column=0, sticky="w", padx=6, pady=(6, 2))
        m_cid = entry(g, "e.g. C001")
        m_cid.grid(row=1, column=0, sticky="ew", padx=6)
        label(g, "Garment").grid(row=0, column=1, sticky="w", padx=6, pady=(6, 2))
        gvar = ctk.StringVar(value=GARMENTS[0])
        dropdown(g, GARMENTS, gvar).grid(row=1, column=1, sticky="ew", padx=6)

        self._me = {}
        for i, f in enumerate(MEAS_FIELDS):
            r, c = 2 + (i // 4) * 2, i % 4
            label(g, f).grid(row=r, column=c, sticky="w", padx=6, pady=(10, 2))
            e = entry(g, "inches")
            e.grid(row=r + 1, column=c, sticky="ew", padx=6)
            self._me[f] = e

        label(g, "Notes").grid(row=6, column=0, sticky="w", padx=6, pady=(10, 2))
        m_notes = entry(g, "e.g. loose fit, slim collar")
        m_notes.grid(row=7, column=0, columnspan=4, sticky="ew", padx=6)

        self._mmsg = label(af, "", color=SUCCESS)
        self._mmsg.pack(anchor="w", padx=14, pady=(6, 2))

        def clear_m():
            for e in list(self._me.values()) + [m_cid, m_notes]:
                e.delete(0, "end")

        def add_m():
            cid = m_cid.get().strip().upper()
            if cid not in customer_names():
                msg(self._mmsg, "Customer ID not found — add the customer first.", False)
                return
            vals = []
            for f in MEAS_FIELDS:
                v = self._me[f].get().strip()
                if v:
                    try:
                        float(v)
                    except ValueError:
                        msg(self._mmsg, f"{f} must be a number.", False)
                        return
                vals.append(v or "-")
            if all(v == "-" for v in vals):
                msg(self._mmsg, "Enter at least one measurement.", False)
                return
            mid  = next_id(MEASUREMENTS_FILE, "M")
            line = "|".join([mid, cid, gvar.get()] + vals +
                            [clean(m_notes.get()) or "-",
                             datetime.now().strftime("%d/%m/%Y")])
            data = load_data(MEASUREMENTS_FILE)
            data.append(line)
            save_data(MEASUREMENTS_FILE, data)
            msg(self._mmsg, f"Measurements saved!  ID: {mid}")
            clear_m()
            do_view_m()

        btn_row = ctk.CTkFrame(af, fg_color="transparent")
        btn_row.pack(anchor="w", padx=14, pady=(4, 12))
        button(btn_row, "Save Measurements", add_m, w=170).pack(side="left", padx=(0, 10))
        ghost_button(btn_row, "Clear", clear_m, w=90).pack(side="left")

        # ── Table ──
        vf = tb.tab("  📏  Table  ")
        vr = ctk.CTkFrame(vf, fg_color="transparent")
        vr.pack(fill="x", padx=10, pady=(12, 8))
        label(vr, "Customer:").pack(side="left", padx=(10, 8))
        v_cid = entry(vr, "Customer ID or name (blank = all)")
        v_cid.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self._mtbl = table_box(vf, 280)
        self._mtbl.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        def do_view_m():
            kw    = v_cid.get().strip().lower()
            names = customer_names()
            rows  = []
            for line in load_data(MEASUREMENTS_FILE):
                pts = line.split("|")
                if len(pts) < 13:
                    continue
                name = names.get(pts[1], "?")
                if kw and kw != pts[1].lower() and kw not in name.lower():
                    continue
                rows.append([pts[0], pts[1], name, pts[2]] + pts[3:11] + [pts[12], pts[11]])
            fill_table(self._mtbl, rows,
                       ["ID", "Cust", "Name", "Garment"] + MEAS_FIELDS + ["Date", "Notes"],
                       w=12)

        button(vr, "Search", do_view_m, w=90).pack(side="left")
        v_cid.bind("<Return>", lambda e: do_view_m())
        do_view_m()

        # ── Delete ──
        dt = tb.tab("  🗑  Delete  ")
        di = ctk.CTkFrame(dt, fg_color="transparent")
        di.pack(fill="x", padx=10, pady=20)
        label(di, "Enter Measurement ID to delete:").pack(anchor="w", padx=10, pady=(0, 6))
        del_mid = entry(di, "e.g. M001", w=220)
        del_mid.pack(anchor="w", padx=10, pady=(0, 14))
        self._mdelmsg = label(di, "", color=DANGER)
        self._mdelmsg.pack(anchor="w", padx=10, pady=(0, 8))

        def del_m():
            mid      = del_mid.get().strip().upper()
            data     = load_data(MEASUREMENTS_FILE)
            new_data = [l for l in data if l.split("|")[0] != mid]
            if len(new_data) == len(data):
                msg(self._mdelmsg, "Measurement record not found.", False)
                return
            save_data(MEASUREMENTS_FILE, new_data)
            msg(self._mdelmsg, f"Measurement {mid} deleted.", True)
            del_mid.delete(0, "end")
            do_view_m()

        button(di, "Delete Record", del_m, color=DANGER, w=150).pack(anchor="w", padx=10)

    # ── DELIVERY ──
    def _delivery(self):
        p = self.pages["delivery"]

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "Delivery").pack(anchor="w")
        subheading(hdr, "Track every order from the cutting table to the customer").pack(anchor="w", pady=(3, 0))
        divider(p)

        sr = ctk.CTkFrame(p, fg_color="transparent")
        sr.pack(fill="x", padx=30, pady=(0, 16))
        self._dsc = {}
        sr.columnconfigure(tuple(range(len(ORDER_STATUSES))), weight=1, uniform="dcards")
        for i, (status, icon, color) in enumerate(zip(ORDER_STATUSES,
                                       ["⏳", "🧵", "✅", "🚚", "📦"],
                                       [WARN, GLOW, SUCCESS, CYAN, MUTED])):
            c = StatCard(sr, icon, status, color=color, width=120)
            c.grid(row=0, column=i, sticky="nsew", padx=(0, 10))
            self._dsc[status] = c

        tb = tabs(p)
        tb.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        tb.add("  🚚  Track  ")
        tb.add("  🔄  Update  ")
        tb.add("  🕘  History  ")

        # ── Track ──
        tf = tb.tab("  🚚  Track  ")
        tr = ctk.CTkFrame(tf, fg_color="transparent")
        tr.pack(fill="x", padx=10, pady=(10, 6))
        label(tr, "Show:").pack(side="left", padx=(10, 8))
        self._dfilter = ctk.StringVar(value="Active")
        dropdown(tr, ["Active", "Overdue", "All"], self._dfilter, w=150,
                 command=lambda _: self._refresh_delivery()).pack(side="left", padx=(0, 8))
        button(tr, "Refresh", self._refresh_delivery, w=100).pack(side="left")

        self._dtbl = table_box(tf, 240)
        self._dtbl.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        # ── Update ──
        uf = tb.tab("  🔄  Update  ")
        ui = ctk.CTkFrame(uf, fg_color="transparent")
        ui.pack(fill="x", padx=10, pady=12)
        ui.columnconfigure((0, 1), weight=1)
        label(ui, "Order ID").grid(row=0, column=0, sticky="w", padx=10, pady=(0, 4))
        d_oid = entry(ui, "e.g. O001")
        d_oid.grid(row=1, column=0, sticky="ew", padx=10)
        label(ui, "New Status").grid(row=0, column=1, sticky="w", padx=10, pady=(0, 4))
        dvar = ctk.StringVar(value=ORDER_STATUSES[0])
        dropdown(ui, ORDER_STATUSES, dvar).grid(row=1, column=1, sticky="ew", padx=10)
        label(ui, "Note (optional)").grid(row=2, column=0, sticky="w", padx=10, pady=(12, 4))
        d_note = entry(ui, "e.g. Sent with rider Ali / customer collected")
        d_note.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10)

        self._dmsg = label(uf, "", color=SUCCESS)
        self._dmsg.pack(anchor="w", padx=20, pady=(8, 2))

        def do_update():
            oid = d_oid.get().strip().upper()
            if order_status(oid) is None:
                msg(self._dmsg, "Order not found.", False)
                return
            set_order_status(oid, dvar.get(), d_note.get())
            msg(self._dmsg, f"{oid} → {dvar.get()}")
            d_note.delete(0, "end")
            self._refresh_delivery()

        def do_advance():
            oid = d_oid.get().strip().upper()
            cur = order_status(oid)
            if cur is None:
                msg(self._dmsg, "Order not found.", False)
                return
            if cur == "Delivered":
                msg(self._dmsg, f"{oid} is already delivered.", False)
                return
            idx = ORDER_STATUSES.index(cur) if cur in ORDER_STATUSES else -1
            nxt = ORDER_STATUSES[idx + 1]
            set_order_status(oid, nxt, d_note.get())
            msg(self._dmsg, f"{oid}:  {cur} → {nxt}")
            d_note.delete(0, "end")
            self._refresh_delivery()

        br = ctk.CTkFrame(uf, fg_color="transparent")
        br.pack(anchor="w", padx=20, pady=(4, 12))
        button(br, "Advance to Next Stage  ➜", do_advance, w=210).pack(side="left", padx=(0, 10))
        ghost_button(br, "Set Selected Status", do_update, w=170).pack(side="left")

        # ── History ──
        hf = tb.tab("  🕘  History  ")
        hr = ctk.CTkFrame(hf, fg_color="transparent")
        hr.pack(fill="x", padx=10, pady=(12, 8))
        label(hr, "Order ID:").pack(side="left", padx=(10, 8))
        h_oid = entry(hr, "e.g. O001", w=200)
        h_oid.pack(side="left", padx=(0, 8))
        self._htbl = table_box(hf, 240)
        self._htbl.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        def do_hist():
            oid  = h_oid.get().strip().upper()
            rows = []
            for line in load_data(DELIVERIES_FILE):
                pts = line.split("|")
                if len(pts) >= 4 and pts[1] == oid:
                    rows.append([pts[0], pts[2], pts[3], pts[4] if len(pts) > 4 else "-"])
            fill_table(self._htbl, rows, ["Log ID", "Status", "When", "Note"], w=22)

        button(hr, "Show", do_hist, w=90).pack(side="left")
        h_oid.bind("<Return>", lambda e: do_hist())

        self._refresh_delivery()

    def _refresh_delivery(self):
        names  = customer_names()
        counts = {s: 0 for s in ORDER_STATUSES}
        today  = datetime.now().date()
        mode   = self._dfilter.get()
        rows   = []
        for line in load_data(ORDERS_FILE):
            pts = line.split("|")
            if len(pts) < 5:
                continue
            st = norm_status(pts[4])
            if st in counts:
                counts[st] += 1
            due  = parse_date(pts[3])
            days = (due.date() - today).days if due else None
            if st == "Delivered":
                when = "Done"
            elif days is None:
                when = "-"
            elif days < 0:
                when = f"{-days}d OVERDUE"
            elif days == 0:
                when = "Due today"
            else:
                when = f"{days}d left"
            overdue = days is not None and days < 0 and st != "Delivered"
            if mode == "Active" and st == "Delivered":
                continue
            if mode == "Overdue" and not overdue:
                continue
            rows.append((due or datetime.max,
                         [pts[0], names.get(pts[1], pts[1]), pts[2], pts[3], st, when]))
        rows.sort(key=lambda r: r[0])
        fill_table(self._dtbl, [r[1] for r in rows],
                   ["Order", "Customer", "Dress", "Due", "Status", "Timeline"], w=18)
        for s, c in self._dsc.items():
            c.set(counts[s])

    # ── AI CHATBOT ──
    def _chatbot(self):
        p = self.pages["chatbot"]
        self._chat_history = []
        self._chat_busy    = False
        self._chat_queue   = queue.Queue()

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(26, 0))
        heading(hdr, "AI Assistant").pack(anchor="w")
        subheading(hdr, "Ask about orders, deliveries, payments and measurements — or get tailoring advice").pack(anchor="w", pady=(3, 0))
        divider(p)

        # Settings card
        sc = card(p)
        sc.pack(fill="x", padx=30, pady=(0, 12))
        r1 = ctk.CTkFrame(sc, fg_color="transparent")
        r1.pack(fill="x", padx=16, pady=(12, 4))
        r2 = ctk.CTkFrame(sc, fg_color="transparent")
        r2.pack(fill="x", padx=16, pady=(4, 12))

        first = list(PROVIDERS)[0]
        self._prov = ctk.StringVar(value=first)

        def on_prov(choice):
            self._model_e.delete(0, "end")
            self._model_e.insert(0, PROVIDERS[choice]["model"])
            self._key_e.delete(0, "end")
            self._key_e.configure(placeholder_text=f"Paste key, or set {PROVIDERS[choice]['env']}")

        label(r1, "Provider", color=MUTED).pack(side="left", padx=(0, 8))
        dropdown(r1, list(PROVIDERS), self._prov, w=200, command=on_prov).pack(side="left", padx=(0, 18))
        label(r1, "Model", color=MUTED).pack(side="left", padx=(0, 8))
        self._model_e = entry(r1, "model name", w=220)
        self._model_e.insert(0, PROVIDERS[first]["model"])
        self._model_e.pack(side="left")

        label(r2, "API key", color=MUTED).pack(side="left", padx=(0, 8))
        self._key_e = entry(r2, f"Paste key, or set {PROVIDERS[first]['env']}", w=330)
        self._key_e.configure(show="•")
        self._key_e.pack(side="left", padx=(0, 18))
        self._use_data = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(r2, text="Let the AI read shop data", variable=self._use_data,
                        onvalue=True, offvalue=False, text_color=TEXT,
                        fg_color=GLOW, hover_color=GLOW2, border_color=MUTED,
                        font=("Segoe UI", 12)).pack(side="left")

        # Chat card
        cc = card(p)
        cc.pack(fill="both", expand=True, padx=30, pady=(0, 26))
        self._chat_box = ctk.CTkTextbox(
            cc, wrap="word", font=("Segoe UI", 13), corner_radius=10,
            fg_color="#05080f", text_color=TEXT,
            border_color=BORDER, border_width=1,
            scrollbar_button_color=GLOW2)
        self._chat_box.pack(fill="both", expand=True, padx=16, pady=(16, 8))
        self._chat_box.tag_config("you",  foreground=CYAN)
        self._chat_box.tag_config("bot",  foreground=SUCCESS)
        self._chat_box.tag_config("err",  foreground=DANGER)
        self._chat_box.tag_config("muted", foreground=MUTED)
        self._chat_box.configure(state="disabled")

        ir = ctk.CTkFrame(cc, fg_color="transparent")
        ir.pack(fill="x", padx=16, pady=(0, 16))
        self._chat_in = entry(ir, "Ask something…  e.g. Which orders are overdue?")
        self._chat_in.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self._send_btn = button(ir, "Send", self._chat_send, w=90)
        self._send_btn.pack(side="left", padx=(0, 8))
        ghost_button(ir, "Clear", self._chat_clear, w=80).pack(side="left")
        self._chat_in.bind("<Return>", lambda e: self._chat_send())

        self._chat_write("Assistant\n", "bot")
        self._chat_write("Hi! I can answer questions about your orders, deliveries, payments "
                         "and measurements, or help with tailoring questions. Add your API key "
                         "above to start.\n\n")

    def _chat_write(self, text, tag=None):
        b = self._chat_box
        b.configure(state="normal")
        if tag:
            b.insert("end", text, tag)
        else:
            b.insert("end", text)
        b.configure(state="disabled")
        b.see("end")

    def _chat_clear(self):
        if self._chat_busy:
            return
        self._chat_history = []
        self._chat_box.configure(state="normal")
        self._chat_box.delete("1.0", "end")
        self._chat_box.configure(state="disabled")

    def _chat_send(self):
        if self._chat_busy:
            return
        text = self._chat_in.get().strip()
        if not text:
            return
        prov  = self._prov.get()
        model = self._model_e.get().strip() or PROVIDERS[prov]["model"]
        key   = self._key_e.get().strip() or os.environ.get(PROVIDERS[prov]["env"], "")
        if not key:
            self._chat_write(f"⚠  No API key. Paste one above or set {PROVIDERS[prov]['env']}.\n\n", "err")
            return

        self._chat_in.delete(0, "end")
        self._chat_history.append({"role": "user", "content": text})
        self._chat_write("You\n", "you")
        self._chat_write(text + "\n\n")
        self._chat_busy = True
        self._send_btn.configure(state="disabled", text="Thinking…")

        system  = build_system_prompt(self._use_data.get())
        history = list(self._chat_history[-20:])

        def work():
            try:
                self._chat_queue.put((True, call_llm(prov, model, key, system, history)))
            except Exception as e:
                self._chat_queue.put((False, str(e)))

        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._chat_poll)

    def _chat_poll(self):
        try:
            ok, reply = self._chat_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._chat_poll)
            return
        if ok:
            self._chat_history.append({"role": "assistant", "content": reply})
            self._chat_write("Assistant\n", "bot")
            self._chat_write((reply or "(empty reply)") + "\n\n")
        else:
            self._chat_history.pop()   # keep user/assistant turns alternating
            self._chat_write("⚠  " + reply + "\n\n", "err")
        self._chat_busy = False
        self._send_btn.configure(state="normal", text="Send")


# ── RUN ──
if __name__ == "__main__":
    app = App()
    app.mainloop()
