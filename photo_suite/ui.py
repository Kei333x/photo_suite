"""Interfaccia di Photo Suite."""
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from tkinter import colorchooser, filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image, ImageOps, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

from . import ai, core, settings

APP_NAME = "Photo Suite"
VERSION = "1.0"

ACCENT = ("#4F5BD5", "#6C7BFF")
ACCENT_HOVER = ("#3E49B8", "#5868F0")
BG = ("#F3F4F8", "#111318")
SURFACE = ("#FFFFFF", "#1A1D24")
SURFACE_2 = ("#ECEEF4", "#232731")
BORDER = ("#DDE0E8", "#2C313C")
TEXT = ("#161A22", "#E8EAF0")
MUTED = ("#6B7280", "#8A91A0")
DANGER = ("#D64545", "#F06A6A")
SUCCESS = ("#1F9D55", "#43C47A")

PRESETS = {
    "HEIC → JPG": dict(out_format="JPG", quality=95, resize_mode="Nessuno", max_kb=0, metadata="Mantieni"),
    "Web": dict(out_format="WEBP", quality=80, resize_mode="Lato lungo", resize_value=1920, max_kb=0, metadata="Rimuovi tutti"),
    "Email": dict(out_format="JPG", quality=75, resize_mode="Lato lungo", resize_value=1280, max_kb=500, metadata="Rimuovi GPS"),
    "Social": dict(out_format="JPG", quality=90, resize_mode="Larghezza", resize_value=1080, max_kb=0, metadata="Rimuovi tutti"),
    "Vinted/eBay": dict(out_format="JPG", quality=85, resize_mode="Lato lungo", resize_value=1600, max_kb=0, metadata="Rimuovi tutti"),
}

FONT = "Segoe UI"


def F(size=13, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self, initial_paths=()):
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)
        self.cfg = settings.load()
        ctk.set_appearance_mode(self.cfg.get("appearance", "dark"))

        self.title(APP_NAME)
        self.geometry("1360x840")
        self.minsize(1120, 700)
        self.configure(fg_color=BG)
        self._set_icon()

        self.files = []          # percorsi in ordine
        self.info = {}           # path -> dict(format,size,bytes)
        self.thumbs = {}         # path -> PhotoImage
        self.psa_results = {}    # path -> analisi AI
        self.undo_stack = []     # liste di (vecchio, nuovo)
        self.last_output_dir = None
        self.busy = False
        self.events = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self._preview_token = 0

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_queue()
        self._build_panel()
        self._style_tree()
        self.show_page("convert")

        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self._on_drop)
        self.bind("<Delete>", lambda e: self.remove_selected())
        self.bind("<Control-a>", lambda e: None if self._typing() else self.tree.selection_set(self.tree.get_children()))
        self.bind("<Control-o>", lambda e: self.add_files())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(60, self._pump_events)
        if initial_paths:
            self.after(200, lambda: self.add_paths(initial_paths))

    # ------------------------------------------------------------ struttura

    def _set_icon(self):
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        ico = os.path.join(base, "assets", "icon.ico")
        if os.path.exists(ico):
            try:
                self.iconbitmap(ico)
                self.after(250, lambda: self.iconbitmap(ico))  # CTk reimposta l'icona dopo l'avvio
            except Exception:
                pass

    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=SURFACE, border_width=0)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        logo = ctk.CTkFrame(bar, fg_color="transparent")
        logo.grid(row=0, column=0, sticky="ew", padx=20, pady=(24, 28))
        ctk.CTkLabel(logo, text="◆", font=F(30, "bold"), text_color=ACCENT).pack(side="left", pady=(0, 4))
        box = ctk.CTkFrame(logo, fg_color="transparent")
        box.pack(side="left", padx=10)
        ctk.CTkLabel(box, text=APP_NAME, font=F(18, "bold"), text_color=TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(box, text="Strumenti foto", font=F(11), text_color=MUTED, anchor="w").pack(anchor="w")

        self.nav = {}
        items = [("convert", "⇄", "Converti e ottimizza"), ("collage", "▦", "Collage"),
                 ("rename", "✎", "Rinomina in blocco"), ("meta", "⌖", "Metadati e privacy"),
                 ("psa", "★", "Carte PSA · AI")]
        for i, (key, icon, label) in enumerate(items, start=1):
            self.nav[key] = self._nav_button(bar, icon, label, key, i)

        bar.grid_rowconfigure(10, weight=1)
        self.nav["settings"] = self._nav_button(bar, "⚙", "Impostazioni", "settings", 11)

        theme = ctk.CTkSegmentedButton(bar, values=["Scuro", "Chiaro"], command=self._toggle_theme,
                                       font=F(12), selected_color=ACCENT, selected_hover_color=ACCENT_HOVER)
        theme.set("Scuro" if self.cfg.get("appearance") == "dark" else "Chiaro")
        theme.grid(row=12, column=0, sticky="ew", padx=16, pady=(8, 20))

    def _nav_button(self, parent, icon, label, key, row):
        b = ctk.CTkButton(parent, text=f" {icon}    {label}", anchor="w", height=40, corner_radius=10,
                          font=F(13), fg_color="transparent", text_color=TEXT, hover_color=SURFACE_2,
                          command=lambda: self.show_page(key))
        b.grid(row=row, column=0, sticky="ew", padx=12, pady=2)
        return b

    def _build_queue(self):
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.grid(row=0, column=1, sticky="nsew", padx=(20, 10), pady=20)
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="File", font=F(22, "bold"), text_color=TEXT).pack(side="left")
        self.count_label = ctk.CTkLabel(head, text="", font=F(13), text_color=MUTED)
        self.count_label.pack(side="left", padx=12, pady=(6, 0))

        tools = ctk.CTkFrame(wrap, fg_color="transparent")
        tools.grid(row=1, column=0, sticky="ew", pady=(12, 10))
        self._btn(tools, "+  Aggiungi file", self.add_files, primary=True).pack(side="left")
        self._btn(tools, "+  Cartella", self.add_folder).pack(side="left", padx=6)
        self.recursive_var = ctk.BooleanVar(value=self.cfg.get("recursive", False))
        ctk.CTkCheckBox(tools, text="Sottocartelle", variable=self.recursive_var, font=F(12),
                        checkbox_width=18, checkbox_height=18, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                        text_color=MUTED).pack(side="left", padx=8)
        self._btn(tools, "Svuota", self.clear_files, width=70).pack(side="right")
        self._btn(tools, "Rimuovi", self.remove_selected, width=80).pack(side="right", padx=6)
        self._btn(tools, "▼", lambda: self.move_selected(1), width=34).pack(side="right")
        self._btn(tools, "▲", lambda: self.move_selected(-1), width=34).pack(side="right", padx=(0, 4))

        card = ctk.CTkFrame(wrap, fg_color=SURFACE, corner_radius=14, border_width=1, border_color=BORDER)
        card.grid(row=2, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(card, columns=("fmt", "dim", "size"), selectmode="extended", style="Suite.Treeview")
        self.tree.heading("#0", text="Nome", anchor="w")
        self.tree.heading("fmt", text="Formato", anchor="w")
        self.tree.heading("dim", text="Dimensioni", anchor="w")
        self.tree.heading("size", text="Peso", anchor="e")
        self.tree.column("#0", width=320, stretch=True)
        self.tree.column("fmt", width=80, stretch=False)
        self.tree.column("dim", width=120, stretch=False)
        self.tree.column("size", width=90, stretch=False, anchor="e")
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        sb = ctk.CTkScrollbar(card, command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 4))
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda e: self._open_selected())

        self.empty = ctk.CTkFrame(card, fg_color="transparent")
        ctk.CTkLabel(self.empty, text="⇣", font=F(46), text_color=ACCENT).pack()
        ctk.CTkLabel(self.empty, text="Trascina qui foto o cartelle", font=F(17, "bold"), text_color=TEXT).pack(pady=(4, 2))
        ctk.CTkLabel(self.empty, text="HEIC · JPG · PNG · WEBP · AVIF · TIFF · BMP · GIF",
                     font=F(12), text_color=MUTED).pack()
        self._btn(self.empty, "Sfoglia…", self.add_files, primary=True).pack(pady=14)
        self.empty.place(relx=.5, rely=.5, anchor="center")

        prev = ctk.CTkFrame(wrap, fg_color=SURFACE, corner_radius=14, border_width=1, border_color=BORDER, height=230)
        prev.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        prev.grid_propagate(False)
        prev.grid_columnconfigure(1, weight=1)
        prev.grid_rowconfigure(0, weight=1)
        self._blank = ctk.CTkImage(Image.new("RGBA", (1, 1), (0, 0, 0, 0)), size=(1, 1))
        self.preview = ctk.CTkLabel(prev, text="Nessuna anteprima", font=F(12), text_color=MUTED, width=300)
        self.preview.grid(row=0, column=0, padx=14, pady=14, sticky="nsw")
        self.preview_info = ctk.CTkLabel(prev, text="", font=F(12), text_color=MUTED, justify="left", anchor="nw")
        self.preview_info.grid(row=0, column=1, sticky="nw", padx=6, pady=18)

        self.scope_label = ctk.CTkLabel(wrap, text="", font=F(12), text_color=MUTED, anchor="w")
        self.scope_label.grid(row=4, column=0, sticky="ew", pady=(8, 0))

    def _build_panel(self):
        panel = ctk.CTkFrame(self, width=400, fg_color=SURFACE, corner_radius=0)
        panel.grid(row=0, column=2, sticky="nse")
        panel.grid_propagate(False)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)

        self.page_title = ctk.CTkLabel(panel, text="", font=F(19, "bold"), text_color=TEXT, anchor="w")
        self.page_title.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 4))

        self.page_host = ctk.CTkFrame(panel, fg_color="transparent")
        self.page_host.grid(row=1, column=0, sticky="nsew")
        self.page_host.grid_columnconfigure(0, weight=1)
        self.page_host.grid_rowconfigure(0, weight=1)

        foot = ctk.CTkFrame(panel, fg_color=SURFACE_2, corner_radius=0)
        foot.grid(row=2, column=0, sticky="ew")
        foot.grid_columnconfigure(0, weight=1)
        self.progress = ctk.CTkProgressBar(foot, height=6, progress_color=ACCENT, corner_radius=3)
        self.progress.set(0)
        self.progress.grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(14, 6))
        self.status = ctk.CTkLabel(foot, text="Pronto", font=F(12), text_color=MUTED, anchor="w", justify="left",
                                   wraplength=260)
        self.status.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 14))
        self.open_btn = ctk.CTkButton(foot, text="Apri cartella", width=100, height=28, font=F(12),
                                      fg_color="transparent", border_width=1, border_color=BORDER,
                                      text_color=TEXT, hover_color=SURFACE, command=self._open_output)
        self.open_btn.grid(row=1, column=1, padx=(0, 20), pady=(0, 14))
        self.open_btn.grid_remove()

        self.pages = {
            "convert": ("Converti e ottimizza", self._page_convert()),
            "collage": ("Collage", self._page_collage()),
            "rename": ("Rinomina in blocco", self._page_rename()),
            "meta": ("Metadati e privacy", self._page_meta()),
            "psa": ("Carte PSA · AI", self._page_psa()),
            "settings": ("Impostazioni", self._page_settings()),
        }

    def show_page(self, key):
        self.current_page = key
        for k, (_, frame) in self.pages.items():
            frame.grid_remove()
        title, frame = self.pages[key]
        frame.grid(row=0, column=0, sticky="nsew")
        self.page_title.configure(text=title)
        for k, b in self.nav.items():
            active = k == key
            b.configure(fg_color=ACCENT if active else "transparent",
                        text_color=("#FFFFFF", "#FFFFFF") if active else TEXT,
                        hover_color=ACCENT_HOVER if active else SURFACE_2)
        if key == "rename":
            self._refresh_rename_preview()
        if key == "meta":
            self._refresh_meta()
        self._update_scope()

    # ------------------------------------------------------------ widget helper

    def _btn(self, parent, text, cmd, primary=False, width=None, danger=False, height=34):
        kw = dict(text=text, command=cmd, height=height, corner_radius=9, font=F(13, "bold" if primary else "normal"))
        if width:
            kw["width"] = width
        if primary:
            kw.update(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF")
        elif danger:
            kw.update(fg_color="transparent", border_width=1, border_color=DANGER, text_color=DANGER, hover_color=SURFACE_2)
        else:
            kw.update(fg_color=SURFACE_2, hover_color=BORDER, text_color=TEXT)
        return ctk.CTkButton(parent, **kw)

    def _page_frame(self):
        outer = ctk.CTkFrame(self.page_host, fg_color="transparent")
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(0, weight=1)
        body = ctk.CTkScrollableFrame(outer, fg_color="transparent", scrollbar_button_color=BORDER)
        body.grid(row=0, column=0, sticky="nsew", padx=8)
        body.grid_columnconfigure(0, weight=1)
        action = ctk.CTkFrame(outer, fg_color="transparent")
        action.grid(row=1, column=0, sticky="ew", padx=24, pady=(8, 16))
        action.grid_columnconfigure(0, weight=1)
        outer._row = 0
        return outer, body, action

    def _section(self, body, outer, title, hint=None):
        ctk.CTkLabel(body, text=title.upper(), font=F(11, "bold"), text_color=MUTED, anchor="w").grid(
            row=outer._row, column=0, sticky="ew", padx=16, pady=(16, 6))
        outer._row += 1
        box = ctk.CTkFrame(body, fg_color="transparent")
        box.grid(row=outer._row, column=0, sticky="ew", padx=16)
        box.grid_columnconfigure(0, weight=1)
        outer._row += 1
        if hint:
            ctk.CTkLabel(body, text=hint, font=F(11), text_color=MUTED, anchor="w", justify="left",
                         wraplength=330).grid(row=outer._row, column=0, sticky="ew", padx=16, pady=(4, 0))
            outer._row += 1
        return box

    def _seg(self, parent, values, var, command=None):
        s = ctk.CTkSegmentedButton(parent, values=values, variable=var, font=F(12), height=32,
                                   selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
                                   unselected_color=SURFACE_2, unselected_hover_color=BORDER,
                                   fg_color=SURFACE_2, text_color=TEXT, command=command)
        return s

    def _entry(self, parent, var, width=None, placeholder=None):
        kw = dict(textvariable=var, height=32, font=F(13), corner_radius=8, border_color=BORDER,
                  fg_color=SURFACE_2, text_color=TEXT)
        if width:
            kw["width"] = width
        if placeholder:
            kw["placeholder_text"] = placeholder
        return ctk.CTkEntry(parent, **kw)

    def _option(self, parent, values, var, command=None, width=150):
        return ctk.CTkOptionMenu(parent, values=values, variable=var, font=F(12), width=width, height=32,
                                 fg_color=SURFACE_2, button_color=SURFACE_2, button_hover_color=BORDER,
                                 text_color=TEXT, dropdown_font=F(12), corner_radius=8, command=command)

    def _slider(self, parent, var, frm, to, fmt="{:.0f}", command=None):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid_columnconfigure(0, weight=1)
        lbl = ctk.CTkLabel(row, text=fmt.format(var.get()), font=F(12, "bold"), text_color=TEXT, width=46, anchor="e")

        def changed(v):
            lbl.configure(text=fmt.format(float(v)))
            if command:
                command(v)
        ctk.CTkSlider(row, from_=frm, to=to, variable=var, number_of_steps=int(to - frm), command=changed,
                      button_color=ACCENT, button_hover_color=ACCENT_HOVER, progress_color=ACCENT
                      ).grid(row=0, column=0, sticky="ew")
        lbl.grid(row=0, column=1, padx=(8, 0))
        row.refresh = lambda: lbl.configure(text=fmt.format(var.get()))
        return row

    def _labeled(self, box, row, label, widget):
        ctk.CTkLabel(box, text=label, font=F(12), text_color=TEXT, anchor="w").grid(row=row, column=0, sticky="w", pady=4)
        widget.grid(row=row, column=1, sticky="e", pady=4)

    # ------------------------------------------------------------ pagina: converti

    def _page_convert(self):
        outer, body, action = self._page_frame()
        saved = self.cfg.get("convert", {})
        d = core.ConvertOptions()
        self.cv = {
            "out_format": ctk.StringVar(value=saved.get("out_format", d.out_format)),
            "quality": ctk.IntVar(value=saved.get("quality", d.quality)),
            "resize_mode": ctk.StringVar(value=saved.get("resize_mode", d.resize_mode)),
            "resize_value": ctk.StringVar(value=str(saved.get("resize_value", d.resize_value))),
            "max_kb": ctk.StringVar(value=str(saved.get("max_kb", 0) or "")),
            "metadata": ctk.StringVar(value=saved.get("metadata", d.metadata)),
            "watermark": ctk.StringVar(value=saved.get("watermark", "")),
            "watermark_pos": ctk.StringVar(value=saved.get("watermark_pos", d.watermark_pos)),
            "watermark_opacity": ctk.IntVar(value=saved.get("watermark_opacity", d.watermark_opacity)),
            "output": ctk.StringVar(value=saved.get("output", "Stessa cartella")),
            "suffix": ctk.StringVar(value=saved.get("suffix", "")),
            "delete_original": ctk.BooleanVar(value=False),
        }
        if self.cv["output"].get() not in ("Stessa cartella", "Sottocartella") and not os.path.isdir(self.cv["output"].get()):
            self.cv["output"].set("Stessa cartella")

        box = self._section(body, outer, "Preset rapidi")
        self.preset_var = ctk.StringVar(value="")
        grid = ctk.CTkFrame(box, fg_color="transparent")
        grid.grid(row=0, column=0, sticky="ew")
        for i, name in enumerate(PRESETS):
            b = ctk.CTkButton(grid, text=name, height=30, corner_radius=15, font=F(12), fg_color=SURFACE_2,
                              hover_color=BORDER, text_color=TEXT, border_width=1, border_color=BORDER,
                              command=lambda n=name: self._apply_preset(n))
            b.grid(row=i // 3, column=i % 3, padx=3, pady=3, sticky="ew")
            grid.grid_columnconfigure(i % 3, weight=1)

        box = self._section(body, outer, "Formato di uscita")
        self._seg(box, list(core.OUTPUT_FORMATS), self.cv["out_format"], lambda v: self._sync_convert()).grid(row=0, column=0, sticky="ew")
        self.quality_row = ctk.CTkFrame(box, fg_color="transparent")
        self.quality_row.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self.quality_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self.quality_row, text="Qualità", font=F(12), text_color=TEXT).grid(row=0, column=0, padx=(0, 12))
        self.quality_slider = self._slider(self.quality_row, self.cv["quality"], 40, 100)
        self.quality_slider.grid(row=0, column=1, sticky="ew")

        box = self._section(body, outer, "Dimensioni", "Le foto non vengono mai ingrandite con «Lato lungo».")
        box.grid_columnconfigure(1, weight=0)
        self._option(box, ["Nessuno", "Lato lungo", "Larghezza", "Altezza", "Percentuale"], self.cv["resize_mode"],
                     lambda v: self._sync_convert(), width=160).grid(row=0, column=0, sticky="w")
        self.resize_entry = self._entry(box, self.cv["resize_value"], width=90)
        self.resize_entry.grid(row=0, column=1, sticky="e", padx=(8, 0))
        self.resize_unit = ctk.CTkLabel(box, text="px", font=F(12), text_color=MUTED, width=20)
        self.resize_unit.grid(row=0, column=2, padx=(6, 0))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(row, text="Peso max per file  (vuoto = nessun limite)", font=F(12), text_color=TEXT).grid(row=0, column=0, sticky="w")
        self._entry(row, self.cv["max_kb"], width=90, placeholder="off").grid(row=0, column=1)
        ctk.CTkLabel(row, text="KB", font=F(12), text_color=MUTED, width=20).grid(row=0, column=2, padx=(6, 0))

        box = self._section(body, outer, "Metadati")
        self._seg(box, ["Mantieni", "Rimuovi GPS", "Rimuovi tutti"], self.cv["metadata"]).grid(row=0, column=0, sticky="ew")

        box = self._section(body, outer, "Filigrana", "Testo in sovraimpressione; lascia vuoto per non applicarla.")
        box.grid_columnconfigure(1, weight=1)
        self._entry(box, self.cv["watermark"], placeholder="es. © Nome 2026").grid(row=0, column=0, columnspan=2, sticky="ew")
        self._option(box, ["Basso destra", "Basso sinistra", "Alto destra", "Alto sinistra", "Centro"],
                     self.cv["watermark_pos"], width=150).grid(row=1, column=0, sticky="w", pady=(8, 0))
        self._slider(box, self.cv["watermark_opacity"], 10, 100, "{:.0f}%").grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=(8, 0))

        box = self._section(body, outer, "Destinazione")
        box.grid_columnconfigure(1, weight=1)
        self.output_menu = self._option(box, ["Stessa cartella", "Sottocartella", "Scegli cartella…"],
                                        ctk.StringVar(value=self._output_label()), self._choose_output, width=180)
        self.output_menu.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(box, text="Suffisso", font=F(12), text_color=MUTED).grid(row=0, column=1, sticky="e", padx=6)
        self._entry(box, self.cv["suffix"], width=80, placeholder="_web").grid(row=0, column=2, sticky="e")
        self.output_path_label = ctk.CTkLabel(box, text="", font=F(11), text_color=MUTED, anchor="w", wraplength=330, justify="left")
        self.output_path_label.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ctk.CTkCheckBox(box, text="Elimina gli originali dopo la conversione", variable=self.cv["delete_original"],
                        font=F(12), text_color=DANGER, fg_color=DANGER, hover_color=DANGER, border_color=DANGER,
                        checkbox_width=18, checkbox_height=18).grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))

        self.convert_btn = self._btn(action, "Converti", self.run_convert, primary=True, height=44)
        self.convert_btn.grid(row=0, column=0, sticky="ew")
        self._sync_convert()
        return outer

    def _output_label(self):
        v = self.cv["output"].get()
        return v if v in ("Stessa cartella", "Sottocartella") else "Cartella scelta"

    def _choose_output(self, choice):
        if choice == "Scegli cartella…":
            path = filedialog.askdirectory(title="Cartella di destinazione")
            if path:
                self.cv["output"].set(path)
            self.output_menu.set(self._output_label())
        else:
            self.cv["output"].set(choice)
        self._sync_convert()

    def _sync_convert(self):
        fmt = self.cv["out_format"].get()
        lossy = fmt in ("JPG", "WEBP", "AVIF", "Originale")
        self.quality_row.grid() if lossy else self.quality_row.grid_remove()
        mode = self.cv["resize_mode"].get()
        self.resize_entry.configure(state="disabled" if mode == "Nessuno" else "normal")
        self.resize_unit.configure(text="%" if mode == "Percentuale" else "px")
        out = self.cv["output"].get()
        self.output_path_label.configure(text={"Stessa cartella": "Accanto ai file originali",
                                               "Sottocartella": "In una cartella «convertite» accanto agli originali"}.get(out, out))

    def _apply_preset(self, name):
        p = PRESETS[name]
        for k, v in p.items():
            self.cv[k].set(str(v) if k in ("resize_value", "max_kb") and v else ("" if k == "max_kb" else v))
        self.quality_slider.refresh()
        self._sync_convert()
        self._set_status(f"Preset «{name}» applicato", MUTED)

    def _convert_options(self):
        def num(var, default=0):
            try:
                return int(float(var.get() or default))
            except ValueError:
                return default
        o = core.ConvertOptions(
            out_format=self.cv["out_format"].get(), quality=int(self.cv["quality"].get()),
            resize_mode=self.cv["resize_mode"].get(), resize_value=max(1, num(self.cv["resize_value"], 1920)),
            max_kb=max(0, num(self.cv["max_kb"])), metadata=self.cv["metadata"].get(),
            watermark=self.cv["watermark"].get(), watermark_pos=self.cv["watermark_pos"].get(),
            watermark_opacity=int(self.cv["watermark_opacity"].get()), output=self.cv["output"].get(),
            suffix=self.cv["suffix"].get(), delete_original=self.cv["delete_original"].get())
        self.cfg["convert"] = {k: getattr(o, k) for k in ("out_format", "quality", "resize_mode", "resize_value",
                                                          "max_kb", "metadata", "watermark", "watermark_pos",
                                                          "watermark_opacity", "output", "suffix")}
        settings.save(self.cfg)
        return o

    def run_convert(self):
        targets = self._targets()
        if not targets:
            return
        opts = self._convert_options()
        if opts.delete_original and not messagebox.askyesno(
                APP_NAME, f"Gli originali di {len(targets)} file verranno eliminati dopo la conversione.\nContinuare?"):
            return
        totals = {"before": 0, "after": 0}

        def work(path):
            out, b, a = core.convert_image(path, opts)
            totals["before"] += b
            totals["after"] += a
            return out

        def done(results, errors):
            outs = [r for r in results.values() if r]
            for src, out in results.items():
                if opts.delete_original:
                    self._replace_path(src, out)
            if outs:
                self.last_output_dir = os.path.dirname(outs[0])
            saved = totals["before"] - totals["after"]
            pct = (saved / totals["before"] * 100) if totals["before"] else 0
            msg = f"✓ {len(outs)} file · {core.human_size(totals['before'])} → {core.human_size(totals['after'])}"
            msg += f" ({'−' if pct >= 0 else '+'}{abs(pct):.0f}%)"
            self._finish(msg, errors)

        self.run_batch("Conversione", targets, work, done)

    # ------------------------------------------------------------ pagina: collage

    def _page_collage(self):
        outer, body, action = self._page_frame()
        s = self.cfg.get("collage", {})
        self.cl = {
            "mode": ctk.StringVar(value=s.get("mode", "Unico collage")),
            "layout": ctk.StringVar(value=s.get("layout", "Griglia")),
            "columns": ctk.StringVar(value=s.get("columns", "Auto")),
            "fit": ctk.StringVar(value=s.get("fit", "Adatta")),
            "spacing": ctk.IntVar(value=s.get("spacing", 16)),
            "margin": ctk.IntVar(value=s.get("margin", 16)),
            "bg": ctk.StringVar(value=s.get("bg", "#FFFFFF")),
        }
        box = self._section(body, outer, "Modalità",
                            "«A coppie» crea un collage ogni 2 file nell'ordine della lista (es. fronte + retro). "
                            "Usa ▲ ▼ per riordinare.")
        self._seg(box, ["Unico collage", "A coppie"], self.cl["mode"]).grid(row=0, column=0, sticky="ew")

        box = self._section(body, outer, "Disposizione")
        self._seg(box, ["Griglia", "Orizzontale", "Verticale"], self.cl["layout"]).grid(row=0, column=0, columnspan=2, sticky="ew")
        box.grid_columnconfigure(1, weight=1)
        self._labeled(box, 1, "Colonne (griglia)", self._option(box, ["Auto", "1", "2", "3", "4", "5", "6"], self.cl["columns"], width=100))
        self._labeled(box, 2, "Adattamento", self._seg(box, ["Adatta", "Riempi"], self.cl["fit"]))

        box = self._section(body, outer, "Spazi")
        box.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(box, text="Spaziatura", font=F(12), text_color=TEXT).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self._slider(box, self.cl["spacing"], 0, 100, "{:.0f}px").grid(row=0, column=1, sticky="ew")
        ctk.CTkLabel(box, text="Margine", font=F(12), text_color=TEXT).grid(row=1, column=0, sticky="w", padx=(0, 12), pady=(8, 0))
        self._slider(box, self.cl["margin"], 0, 100, "{:.0f}px").grid(row=1, column=1, sticky="ew", pady=(8, 0))

        box = self._section(body, outer, "Sfondo")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.grid(row=0, column=0, sticky="w")
        for color in ("#FFFFFF", "#000000", "#1A1D24", "#F3EDE2", "#E5E7EB"):
            ctk.CTkButton(row, text="", width=30, height=30, corner_radius=15, fg_color=color, hover_color=color,
                          border_width=1, border_color=BORDER, command=lambda c=color: self._set_bg(c)).pack(side="left", padx=3)
        ctk.CTkButton(row, text="…", width=30, height=30, corner_radius=15, fg_color=SURFACE_2, hover_color=BORDER,
                      text_color=TEXT, command=self._pick_bg).pack(side="left", padx=3)
        self.bg_swatch = ctk.CTkLabel(row, text=self.cl["bg"].get(), font=F(12), text_color=MUTED)
        self.bg_swatch.pack(side="left", padx=10)

        action.grid_columnconfigure(1, weight=1)
        self._btn(action, "Anteprima", self.preview_collage, height=44).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._btn(action, "Crea collage", self.run_collage, primary=True, height=44).grid(row=0, column=1, sticky="ew")
        return outer

    def _set_bg(self, c):
        self.cl["bg"].set(c)
        self.bg_swatch.configure(text=c)

    def _pick_bg(self):
        c = colorchooser.askcolor(color=self.cl["bg"].get(), title="Colore sfondo")[1]
        if c:
            self._set_bg(c)

    def _collage_kwargs(self):
        cols = self.cl["columns"].get()
        self.cfg["collage"] = {k: v.get() for k, v in self.cl.items()}
        settings.save(self.cfg)
        return dict(layout=self.cl["layout"].get(), columns=0 if cols == "Auto" else int(cols),
                    spacing=int(self.cl["spacing"].get()), margin=int(self.cl["margin"].get()),
                    bg=self.cl["bg"].get(), fit=self.cl["fit"].get())

    def _collage_groups(self, targets):
        if self.cl["mode"].get() == "A coppie":
            return [targets[i:i + 2] for i in range(0, len(targets) - 1, 2)]
        return [targets]

    def preview_collage(self):
        targets = self._targets(minimum=2)
        if not targets:
            return
        group = self._collage_groups(targets)[0]
        kw = self._collage_kwargs()
        kw["max_cell"] = 700
        self._set_status("Genero anteprima…", MUTED)

        def job():
            img = core.build_collage(group, **kw)
            self.events.put(("call", lambda: self._show_image_window(img, "Anteprima collage")))
            self.events.put(("call", lambda: self._set_status("Anteprima pronta", MUTED)))
        self.pool.submit(self._guard(job))

    def run_collage(self):
        targets = self._targets(minimum=2)
        if not targets:
            return
        groups = self._collage_groups(targets)
        kw = self._collage_kwargs()
        if len(groups) == 1:
            first = groups[0][0]
            name = f"collage_{datetime.now():%Y%m%d_%H%M%S}.jpg"
            dest = filedialog.asksaveasfilename(title="Salva collage", initialdir=os.path.dirname(first),
                                                initialfile=name, defaultextension=".jpg",
                                                filetypes=[("JPEG", "*.jpg"), ("PNG", "*.png")])
            if not dest:
                return
        else:
            dest = None

        def work(group):
            img = core.build_collage(group, **kw)
            if dest:
                if dest.lower().endswith(".png"):
                    img.save(core.unique_path(dest), "PNG", optimize=True)
                    return dest
                return core.save_jpeg(img, dest)
            stem = os.path.splitext(os.path.basename(group[0]))[0]
            return core.save_jpeg(img, os.path.join(os.path.dirname(group[0]), f"{stem}_collage.jpg"))

        def done(results, errors):
            outs = [r for r in results.values() if r]
            if outs:
                self.last_output_dir = os.path.dirname(outs[0])
            self._finish(f"✓ {len(outs)} collage creati", errors)

        self.run_batch("Collage", groups, work, done, key=lambda g: g[0])

    def _show_image_window(self, img, title):
        win = ctk.CTkToplevel(self)
        win.title(title)
        win.configure(fg_color=BG)
        sw, sh = self.winfo_screenwidth() * .8, self.winfo_screenheight() * .8
        view = img.copy()
        view.thumbnail((int(sw), int(sh)))
        cimg = ctk.CTkImage(light_image=view, dark_image=view, size=view.size)
        ctk.CTkLabel(win, image=cimg, text="").pack(padx=16, pady=16)
        ctk.CTkLabel(win, text=f"{img.width} × {img.height} px (anteprima ridotta)", font=F(12), text_color=MUTED).pack(pady=(0, 12))
        win.after(100, win.lift)
        win.after(120, win.focus_force)

    # ------------------------------------------------------------ pagina: rinomina

    def _page_rename(self):
        outer, body, action = self._page_frame()
        self.rn = {"pattern": ctk.StringVar(value="{nome}"), "start": ctk.StringVar(value="1"),
                   "find": ctk.StringVar(), "replace": ctk.StringVar(), "case": ctk.StringVar(value="Invariato")}
        box = self._section(body, outer, "Schema nome", "Clicca un segnaposto per inserirlo. {data} usa la data di scatto EXIF.")
        self.pattern_entry = self._entry(box, self.rn["pattern"])
        self.pattern_entry.grid(row=0, column=0, sticky="ew")
        chips = ctk.CTkFrame(box, fg_color="transparent")
        chips.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        for i, tok in enumerate(["{nome}", "{n:03}", "{data}", "{ora}", "{cartella}", "{larghezza}x{altezza}"]):
            ctk.CTkButton(chips, text=tok, height=26, corner_radius=13, font=F(11), fg_color=SURFACE_2,
                          hover_color=BORDER, text_color=TEXT, command=lambda t=tok: self._insert_token(t)
                          ).grid(row=i // 3, column=i % 3, padx=2, pady=2, sticky="ew")
            chips.grid_columnconfigure(i % 3, weight=1)

        box = self._section(body, outer, "Opzioni")
        box.grid_columnconfigure(1, weight=1)
        self._labeled(box, 0, "Numero iniziale", self._entry(box, self.rn["start"], width=80))
        self._labeled(box, 1, "Trova", self._entry(box, self.rn["find"], width=180))
        self._labeled(box, 2, "Sostituisci con", self._entry(box, self.rn["replace"], width=180))
        self._labeled(box, 3, "Maiuscole", self._option(box, ["Invariato", "minuscolo", "MAIUSCOLO", "Iniziali Maiuscole"], self.rn["case"], width=180))

        box = self._section(body, outer, "Anteprima")
        self.rename_preview = ctk.CTkTextbox(box, height=240, font=ctk.CTkFont(family="Consolas", size=12),
                                             fg_color=SURFACE_2, text_color=TEXT, corner_radius=8, wrap="none")
        self.rename_preview.grid(row=0, column=0, sticky="ew")
        for v in self.rn.values():
            v.trace_add("write", lambda *a: self._schedule_rename_preview())

        action.grid_columnconfigure(1, weight=1)
        self.undo_btn = self._btn(action, "↶ Annulla", self.undo_rename, height=44, width=110)
        self.undo_btn.grid(row=0, column=0, padx=(0, 6))
        self._btn(action, "Rinomina", self.run_rename, primary=True, height=44).grid(row=0, column=1, sticky="ew")
        return outer

    def _insert_token(self, tok):
        self.pattern_entry.insert("insert", tok)

    def _schedule_rename_preview(self):
        if getattr(self, "_rn_job", None):
            self.after_cancel(self._rn_job)
        self._rn_job = self.after(250, self._refresh_rename_preview)

    def _rename_plan(self, paths):
        try:
            start = int(self.rn["start"].get() or 1)
        except ValueError:
            start = 1
        return core.plan_rename(paths, self.rn["pattern"].get(), start, self.rn["case"].get(),
                                self.rn["find"].get(), self.rn["replace"].get())

    def _refresh_rename_preview(self):
        if not hasattr(self, "rename_preview") or self.current_page != "rename":
            return
        targets = self._targets(quiet=True)[:40]
        self.rename_preview.configure(state="normal")
        self.rename_preview.delete("1.0", "end")
        if not targets:
            self.rename_preview.insert("end", "Aggiungi dei file per vedere l'anteprima.")
        else:
            try:
                for old, new in self._rename_plan(targets):
                    self.rename_preview.insert("end", f"{os.path.basename(old)}\n  → {os.path.basename(new)}\n")
            except Exception as e:
                self.rename_preview.insert("end", f"Schema non valido: {e}")
        self.rename_preview.configure(state="disabled")

    def run_rename(self):
        targets = self._targets()
        if not targets:
            return
        try:
            plan = self._rename_plan(targets)
            done = core.apply_rename(plan)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Rinomina interrotta: {e}")
            return
        for old, new in done:
            self._replace_path(old, new)
        if done:
            self.undo_stack.append(done)
        self._refresh_rename_preview()
        self._set_status(f"✓ {len(done)} file rinominati · puoi annullare", SUCCESS)

    def undo_rename(self):
        if not self.undo_stack:
            self._set_status("Niente da annullare", MUTED)
            return
        batch = self.undo_stack.pop()
        reverted = core.apply_rename([(new, old) for old, new in reversed(batch) if os.path.exists(new)])
        for new, old in reverted:
            self._replace_path(new, old)
        self._refresh_rename_preview()
        self._set_status(f"↶ Ripristinati {len(reverted)} nomi", SUCCESS)

    # ------------------------------------------------------------ pagina: metadati

    def _page_meta(self):
        outer, body, action = self._page_frame()
        self.mt = {"mode": ctk.StringVar(value="Rimuovi tutti"), "dest": ctk.StringVar(value="Copia _clean")}
        box = self._section(body, outer, "File selezionato")
        self.meta_box = ctk.CTkTextbox(box, height=280, font=F(12), fg_color=SURFACE_2, text_color=TEXT,
                                       corner_radius=8, wrap="word")
        self.meta_box.grid(row=0, column=0, sticky="ew")

        box = self._section(body, outer, "Pulizia", "I JPEG vengono puliti senza ricompressione: qualità identica. "
                                                    "Utile prima di pubblicare o vendere online.")
        self._seg(box, ["Rimuovi tutti", "Solo GPS"], self.mt["mode"]).grid(row=0, column=0, sticky="ew")
        self._seg(box, ["Copia _clean", "Sovrascrivi"], self.mt["dest"]).grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self._btn(action, "Pulisci metadati", self.run_strip, primary=True, height=44).grid(row=0, column=0, sticky="ew")
        return outer

    def _refresh_meta(self):
        if not hasattr(self, "meta_box") or self.current_page != "meta":
            return
        sel = self.tree.selection()
        path = sel[0] if sel else (self.files[0] if self.files else None)
        self.meta_box.configure(state="normal")
        self.meta_box.delete("1.0", "end")
        if not path:
            self.meta_box.insert("end", "Seleziona un file per vederne i metadati.")
        else:
            try:
                for k, v in core.read_metadata(path):
                    self.meta_box.insert("end", f"{k}\n", )
                    self.meta_box.insert("end", f"   {v}\n")
            except Exception as e:
                self.meta_box.insert("end", f"Impossibile leggere i metadati: {e}")
        self.meta_box.configure(state="disabled")

    def run_strip(self):
        targets = self._targets()
        if not targets:
            return
        mode = "gps" if self.mt["mode"].get() == "Solo GPS" else "all"
        overwrite = self.mt["dest"].get() == "Sovrascrivi"

        def work(path):
            if overwrite:
                out = core.strip_metadata(path, mode)
            else:
                stem, ext = os.path.splitext(path)
                out = core.strip_metadata(path, mode, core.unique_path(f"{stem}_clean{ext}"))
            return out

        def done(results, errors):
            outs = [r for r in results.values() if r]
            if outs:
                self.last_output_dir = os.path.dirname(outs[0])
            for src, out in results.items():
                if overwrite and out and out != src and os.path.exists(out):
                    self._replace_path(src, out)
            self._refresh_meta()
            self._finish(f"✓ Metadati rimossi da {len(outs)} file", errors)

        self.run_batch("Pulizia metadati", targets, work, done)

    # ------------------------------------------------------------ pagina: PSA

    def _page_psa(self):
        outer, body, action = self._page_frame()
        self.psa_spacing = ctk.IntVar(value=0)
        box = self._section(body, outer, "Come funziona",
                            "L'AI riconosce fronte/retro, nome, numero carta, seriale e voto PSA. "
                            "Fronte e retro vengono abbinati tramite il seriale, in qualsiasi ordine.")
        steps = [("1", "Analizza", "Legge le carte (serve la chiave OpenRouter)"),
                 ("2", "Rinomina", "Nome_Numero_XXX_front / _back"),
                 ("3", "Collage", "Fronte | retro → Nome_Numero_Seriale.jpg")]
        for i, (n, t, d) in enumerate(steps):
            r = ctk.CTkFrame(box, fg_color=SURFACE_2, corner_radius=10)
            r.grid(row=i, column=0, sticky="ew", pady=3)
            ctk.CTkLabel(r, text=n, font=F(14, "bold"), text_color=ACCENT, width=30).pack(side="left", padx=(10, 4), pady=10)
            ctk.CTkLabel(r, text=t, font=F(13, "bold"), text_color=TEXT).pack(side="left")
            ctk.CTkLabel(r, text=d, font=F(11), text_color=MUTED).pack(side="left", padx=8)

        box = self._section(body, outer, "Collage PSA")
        box.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(box, text="Spaziatura", font=F(12), text_color=TEXT).grid(row=0, column=0, padx=(0, 12))
        self._slider(box, self.psa_spacing, 0, 60, "{:.0f}px").grid(row=0, column=1, sticky="ew")

        box = self._section(body, outer, "Risultati analisi")
        self.psa_box = ctk.CTkTextbox(box, height=230, font=ctk.CTkFont(family="Consolas", size=11),
                                      fg_color=SURFACE_2, text_color=TEXT, corner_radius=8, wrap="none")
        self.psa_box.grid(row=0, column=0, sticky="ew")
        self.psa_box.insert("end", "Nessuna analisi eseguita.")
        self.psa_box.configure(state="disabled")

        action.grid_columnconfigure((0, 1, 2), weight=1)
        self._btn(action, "1 · Analizza", lambda: self.run_psa("analyze"), height=44).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._btn(action, "2 · Rinomina", lambda: self.run_psa("rename"), height=44).grid(row=0, column=1, sticky="ew", padx=4)
        self._btn(action, "3 · Collage", lambda: self.run_psa("collage"), primary=True, height=44).grid(row=0, column=2, sticky="ew", padx=(4, 0))
        return outer

    def _render_psa(self):
        self.psa_box.configure(state="normal")
        self.psa_box.delete("1.0", "end")
        merged = {}
        for card in ai.group_cards({p: r for p, r in self.psa_results.items() if p in self.files}):
            for side in ("front", "back"):
                if card[side]:
                    merged[card[side]] = dict(card["info"], side=side)
        for path in self.files:
            r = merged.get(path)
            if not r:
                continue
            self.psa_box.insert("end", f"{os.path.basename(path)[:34]}\n")
            self.psa_box.insert("end", f"  {r['side']:<5} {r['name'] or '?'} #{r['number'] or '?'} "
                                       f"· cert {r['serial'] or '?'} · PSA {r['grade'] or '?'}\n")
        self.psa_box.configure(state="disabled")

    def run_psa(self, step):
        targets = self._targets()
        if not targets:
            return
        key, model = self.cfg.get("api_key"), self.cfg.get("model")
        if not key:
            messagebox.showwarning(APP_NAME, "Inserisci la chiave API OpenRouter in Impostazioni.")
            self.show_page("settings")
            return
        missing = [p for p in targets if p not in self.psa_results]

        def after_analysis(results, errors):
            self.psa_results.update({p: r for p, r in results.items() if r})
            self._render_psa()
            if step == "analyze" or errors and not any(p in self.psa_results for p in targets):
                self._finish(f"✓ {len(results) - len(errors)} carte analizzate", errors)
                return
            ready = {p: self.psa_results[p] for p in targets if p in self.psa_results}
            (self._psa_rename if step == "rename" else self._psa_collage)(ready, errors)

        if missing:
            self.run_batch("Analisi AI", missing, lambda p: ai.analyze_card(p, key, model), after_analysis, workers=4)
        else:
            after_analysis({}, [])

    def _psa_rename(self, ready, prev_errors):
        cards = ai.group_cards(ready)
        plan, taken = [], set()
        for card in cards:
            info = dict(card["info"])
            if card["back"] and not card["front"] and not info.get("name") and info.get("serial"):
                info.update(self._find_front_in_folder(card["back"], info["serial"]) or {})
            stem = ai.card_stem(info)
            for side in ("front", "back"):
                src = card[side]
                if src:
                    ext = os.path.splitext(src)[1].lower()
                    dst = os.path.join(os.path.dirname(src), f"{stem}_{side}{ext}")
                    if os.path.normcase(dst) != os.path.normcase(src):
                        base, k = dst, 1
                        while os.path.exists(dst) or os.path.normcase(dst) in taken:
                            dst = f"{os.path.splitext(base)[0]}_{k}{ext}"
                            k += 1
                    taken.add(os.path.normcase(dst))
                    plan.append((src, dst))
        done = core.apply_rename(plan)
        for old, new in done:
            self._replace_path(old, new)
        if done:
            self.undo_stack.append(done)
        self._render_psa()
        self._finish(f"✓ {len(done)} file rinominati (annullabile da «Rinomina»)", prev_errors)

    def _find_front_in_folder(self, back_path, serial):
        """Retro senza fronte nel lotto: cerca nella cartella un file *_XXX_front già rinominato."""
        last3 = serial[-3:].zfill(3)
        for f in os.listdir(os.path.dirname(back_path)):
            stem = os.path.splitext(f)[0]
            parts = stem.split("_")
            if stem.endswith("_front") and len(parts) >= 4 and parts[-2] == last3:
                return {"name": "_".join(parts[:-3]), "number": parts[-3]}
        return None

    def _psa_collage(self, ready, prev_errors):
        cards = [c for c in ai.group_cards(ready) if c["front"] and c["back"]]
        unpaired = sum(1 for c in ai.group_cards(ready) if not (c["front"] and c["back"]))
        if not cards:
            self._finish("Nessuna coppia fronte/retro trovata", prev_errors)
            return
        spacing = int(self.psa_spacing.get())

        def work(card):
            img = core.build_collage([card["front"], card["back"]], layout="Orizzontale", spacing=spacing,
                                     margin=spacing, bg="#FFFFFF", fit="Adatta", max_cell=3000)
            info = card["info"]
            name = core.sanitize(info.get("name") or "Unknown").replace(" ", "_")
            fname = f"{name}_{info.get('number') or '000'}_{info.get('serial') or '000'}.jpg"
            return core.save_jpeg(img, os.path.join(os.path.dirname(card["front"]), fname), quality=95)

        def done(results, errors):
            outs = [r for r in results.values() if r]
            if outs:
                self.last_output_dir = os.path.dirname(outs[0])
            msg = f"✓ {len(outs)} collage PSA creati"
            if unpaired:
                msg += f" · {unpaired} file senza coppia"
            self._finish(msg, prev_errors + errors)

        self.run_batch("Collage PSA", cards, work, done, key=lambda c: c["front"])

    # ------------------------------------------------------------ pagina: impostazioni

    def _page_settings(self):
        outer, body, action = self._page_frame()
        self.st_key = ctk.StringVar(value=self.cfg.get("api_key", ""))
        self.st_model = ctk.StringVar(value=self.cfg.get("model", "google/gemini-2.5-flash"))
        box = self._section(body, outer, "OpenRouter (Carte PSA)",
                            "La chiave è salvata solo su questo PC in " + settings.PATH)
        box.grid_columnconfigure(0, weight=1)
        self.key_entry = self._entry(box, self.st_key)
        self.key_entry.configure(show="•")
        self.key_entry.grid(row=0, column=0, sticky="ew")
        self._btn(box, "👁", self._toggle_key, width=36).grid(row=0, column=1, padx=(6, 0))
        ctk.CTkLabel(box, text="Modello", font=F(12), text_color=TEXT, anchor="w").grid(row=1, column=0, sticky="w", pady=(10, 4))
        self._entry(box, self.st_model).grid(row=2, column=0, columnspan=2, sticky="ew")
        self._btn(box, "Verifica chiave", self._test_key).grid(row=3, column=0, sticky="w", pady=(10, 0))

        box = self._section(body, outer, "Scorciatoie")
        tips = ("Trascina file o cartelle nella finestra\nCtrl+O  aggiungi file\nCtrl+A  seleziona tutto\n"
                "Canc  rimuovi dalla lista\nDoppio clic  apri il file\n\nLe azioni lavorano sui file selezionati; "
                "senza selezione, su tutta la lista.")
        ctk.CTkLabel(box, text=tips, font=F(12), text_color=MUTED, justify="left", anchor="w").grid(row=0, column=0, sticky="w")

        box = self._section(body, outer, "Informazioni")
        ctk.CTkLabel(box, text=f"{APP_NAME} {VERSION}", font=F(12), text_color=MUTED, anchor="w").grid(row=0, column=0, sticky="w")

        self._btn(action, "Salva impostazioni", self._save_settings, primary=True, height=44).grid(row=0, column=0, sticky="ew")
        return outer

    def _toggle_key(self):
        self.key_entry.configure(show="" if self.key_entry.cget("show") else "•")

    def _save_settings(self):
        self.cfg["api_key"] = self.st_key.get().strip()
        self.cfg["model"] = self.st_model.get().strip() or "google/gemini-2.5-flash"
        settings.save(self.cfg)
        self._set_status("✓ Impostazioni salvate", SUCCESS)

    def _test_key(self):
        key = self.st_key.get().strip()
        self._set_status("Verifica in corso…", MUTED)

        def job():
            try:
                data = ai.test_key(key, self.st_model.get())
                usage = data.get("usage")
                msg = "✓ Chiave valida" + (f" · utilizzo ${usage:.2f}" if isinstance(usage, (int, float)) else "")
                self.events.put(("call", lambda: self._set_status(msg, SUCCESS)))
            except Exception as e:
                self.events.put(("call", lambda: self._set_status(f"✕ {e}", DANGER)))
        self.pool.submit(job)

    # ------------------------------------------------------------ coda file

    def add_files(self):
        exts = " ".join(f"*{e}" for e in sorted(core.INPUT_EXT))
        paths = filedialog.askopenfilenames(title="Aggiungi foto", filetypes=[("Immagini", exts), ("Tutti i file", "*.*")])
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        folder = filedialog.askdirectory(title="Aggiungi cartella")
        if folder:
            self.add_paths([folder])

    def _on_drop(self, event):
        self.add_paths(self.tk.splitlist(event.data))

    def add_paths(self, paths):
        recursive = self.recursive_var.get()
        if recursive != self.cfg.get("recursive"):
            self.cfg["recursive"] = recursive
            settings.save(self.cfg)
        new = []
        known = set(self.files)
        for p in paths:
            p = os.path.normpath(p)
            items = core.scan_folder(p, recursive) if os.path.isdir(p) else ([p] if core.is_image(p) else [])
            for f in items:
                if f not in known:
                    known.add(f)
                    new.append(f)
        for f in new:
            self.files.append(f)
            self.tree.insert("", "end", iid=f, text="  " + os.path.basename(f), values=("…", "", ""))
            self.pool.submit(self._load_thumb, f)
        self._refresh_counts()
        if new:
            self._set_status(f"Aggiunti {len(new)} file", MUTED)
        elif paths:
            self._set_status("Nessuna nuova immagine trovata", MUTED)

    def _load_thumb(self, path):
        try:
            info = core.image_info(path)
            with Image.open(path) as im:
                im.draft("RGB", (96, 96))
                im = im.copy()
            im = ImageOps.exif_transpose(im)
            im.thumbnail((34, 34))
            canvas = Image.new("RGBA", (36, 36), (0, 0, 0, 0))
            canvas.paste(im.convert("RGBA"), ((36 - im.width) // 2, (36 - im.height) // 2))
            self.events.put(("thumb", (path, canvas, info)))
        except Exception as e:
            self.events.put(("thumb", (path, None, {"format": "ERR", "size": (0, 0), "bytes": 0, "error": str(e)})))

    def _apply_thumb(self, path, img, info):
        if not self.tree.exists(path):
            return
        self.info[path] = info
        vals = (info["format"], f"{info['size'][0]} × {info['size'][1]}" if info["size"][0] else "illeggibile",
                core.human_size(info["bytes"]) if info["bytes"] else "")
        self.tree.item(path, values=vals)
        if img is not None:
            photo = ImageTk.PhotoImage(img)
            self.thumbs[path] = photo
            self.tree.item(path, image=photo)
        self._refresh_counts()

    def remove_selected(self):
        if self._typing():
            return
        sel = self.tree.selection()
        for p in sel:
            self.tree.delete(p)
            self.files.remove(p)
            self.thumbs.pop(p, None)
        self._refresh_counts()

    def _typing(self):
        return self.focus_get().__class__.__name__ in ("Entry", "Text")

    def clear_files(self):
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.thumbs.clear()
        self._refresh_counts()
        self._show_preview(None)

    def move_selected(self, delta):
        sel = [p for p in self.files if p in self.tree.selection()]
        if not sel:
            return
        order = sel if delta < 0 else list(reversed(sel))
        for p in order:
            i = self.files.index(p)
            j = i + delta
            if 0 <= j < len(self.files) and self.files[j] not in sel:
                self.files[i], self.files[j] = self.files[j], self.files[i]
                self.tree.move(p, "", j)
        self.tree.see(sel[0])

    def _replace_path(self, old, new):
        if old not in self.files:
            return
        i = self.files.index(old)
        if new is None or not os.path.exists(new):
            return
        if new in self.files and new != old:  # già presente: togli il duplicato
            self.files.pop(i)
            self.tree.delete(old)
            return
        self.files[i] = new
        if old in self.psa_results:
            self.psa_results[new] = self.psa_results.pop(old)
        sel = old in self.tree.selection()
        image = self.thumbs.pop(old, None)
        self.tree.delete(old)
        self.tree.insert("", i, iid=new, text="  " + os.path.basename(new), values=("…", "", ""),
                         image=image if image else "")
        if image:
            self.thumbs[new] = image
        if sel:
            self.tree.selection_add(new)
        self.pool.submit(self._load_thumb, new)

    def _refresh_counts(self):
        n = len(self.files)
        total = sum(self.info.get(p, {}).get("bytes", 0) for p in self.files)
        self.count_label.configure(text=f"{n} {'file' if n != 1 else 'file'} · {core.human_size(total)}" if n else "")
        if n:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5, rely=.5, anchor="center")
        self._update_scope()

    def _update_scope(self):
        if not hasattr(self, "scope_label"):
            return
        n, s = len(self.files), len(self.tree.selection())
        if not n:
            text = ""
        elif s:
            text = f"Le azioni si applicano ai {s} file selezionati" if s > 1 else "Le azioni si applicano al file selezionato"
        else:
            text = f"Le azioni si applicano a tutti i {n} file (seleziona per limitarle)"
        self.scope_label.configure(text=text)
        label = {"convert": "Converti"}.get(getattr(self, "current_page", ""), None)
        if label and hasattr(self, "convert_btn"):
            count = s or n
            self.convert_btn.configure(text=f"Converti {count} file" if count else "Converti")

    def _targets(self, minimum=1, quiet=False):
        sel = set(self.tree.selection())
        targets = [p for p in self.files if p in sel] if sel else list(self.files)
        if len(targets) < minimum and not quiet:
            self._set_status("Aggiungi dei file per iniziare" if not self.files else
                             f"Servono almeno {minimum} file", DANGER)
            return []
        return targets

    def _on_select(self, _=None):
        self._update_scope()
        sel = self.tree.selection()
        self._show_preview(sel[0] if sel else None)
        if self.current_page == "meta":
            self._refresh_meta()
        elif self.current_page == "rename":
            self._schedule_rename_preview()

    def _show_preview(self, path):
        self._preview_token += 1
        token = self._preview_token
        if not path:
            self.preview.configure(image=self._blank, text="Nessuna anteprima")
            self.preview_info.configure(text="")
            return

        def job():
            img = core.open_image(path)
            img.thumbnail((300, 200))
            self.events.put(("call", lambda: self._set_preview(token, path, img)))
        self.pool.submit(self._guard(job))

    def _set_preview(self, token, path, img):
        if token != self._preview_token:
            return
        cimg = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
        self._preview_img = cimg
        self.preview.configure(image=cimg, text="")
        info = self.info.get(path) or {}
        lines = [os.path.basename(path), ""]
        if info.get("size"):
            w, h = info["size"]
            lines.append(f"{w} × {h} px  ·  {w * h / 1e6:.1f} MP")
            lines.append(f"{info['format']}  ·  {core.human_size(info['bytes'])}")
        lines += ["", os.path.dirname(path)]
        self.preview_info.configure(text="\n".join(lines), wraplength=max(200, self.preview_info.winfo_width() - 10))

    def _open_selected(self):
        sel = self.tree.selection()
        if sel:
            os.startfile(sel[0])

    def _open_output(self):
        if self.last_output_dir and os.path.isdir(self.last_output_dir):
            os.startfile(self.last_output_dir)

    # ------------------------------------------------------------ esecuzione in background

    def _guard(self, fn):
        def wrapped():
            try:
                fn()
            except Exception as e:
                self.events.put(("call", lambda: self._set_status(f"✕ {e}", DANGER)))
        return wrapped

    def run_batch(self, title, items, work, done, key=lambda x: x, workers=2):
        if self.busy:
            self._set_status("Attendi la fine dell'operazione in corso", DANGER)
            return
        self.busy = True
        self.open_btn.grid_remove()
        self.progress.set(0)
        total = len(items)
        self._set_status(f"{title}: 0 / {total}", MUTED)
        started = time.time()

        def runner():
            results, errors = {}, []
            lock = threading.Lock()
            count = [0]

            def one(item):
                k = key(item)
                try:
                    res = work(item)
                except Exception as e:
                    res = None
                    with lock:
                        errors.append(f"{os.path.basename(k)}: {e}")
                with lock:
                    results[k] = res
                    count[0] += 1
                    c = count[0]
                self.events.put(("progress", (title, c, total)))

            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(one, items))
            self.events.put(("done", (done, results, errors, time.time() - started)))

        threading.Thread(target=runner, daemon=True).start()

    def _pump_events(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "thumb":
                    self._apply_thumb(*data)
                elif kind == "progress":
                    title, c, total = data
                    self.progress.set(c / total)
                    self._set_status(f"{title}: {c} / {total}", MUTED)
                elif kind == "done":
                    done, results, errors, elapsed = data
                    self.busy = False
                    try:
                        done(results, errors)
                    except Exception as e:
                        self._set_status(f"✕ {e}", DANGER)
                elif kind == "call":
                    data()
        except queue.Empty:
            pass
        self.after(50, self._pump_events)

    def _finish(self, msg, errors):
        self.progress.set(1)
        if errors:
            msg += f"\n⚠ {len(errors)} errori"
            self._set_status(msg, DANGER)
            messagebox.showwarning(APP_NAME, "Alcuni file non sono stati elaborati:\n\n" + "\n".join(errors[:12]) +
                                   (f"\n… e altri {len(errors) - 12}" if len(errors) > 12 else ""))
        else:
            self._set_status(msg, SUCCESS)
        if self.last_output_dir:
            self.open_btn.grid()

    def _set_status(self, text, color=MUTED):
        self.status.configure(text=text, text_color=color)

    # ------------------------------------------------------------ tema

    def _toggle_theme(self, value):
        mode = "dark" if value == "Scuro" else "light"
        ctk.set_appearance_mode(mode)
        self.cfg["appearance"] = mode
        settings.save(self.cfg)
        self.after(50, self._style_tree)

    def _style_tree(self):
        dark = ctk.get_appearance_mode() == "Dark"
        i = 1 if dark else 0
        bg, fg, head, sel = SURFACE[i], TEXT[i], SURFACE[i], ("#DCE0FF", "#2E3566")[i]
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Suite.Treeview", background=bg, fieldbackground=bg, foreground=fg, rowheight=42,
                        borderwidth=0, relief="flat", font=(FONT, 10))
        style.map("Suite.Treeview", background=[("selected", sel)], foreground=[("selected", fg)])
        style.configure("Suite.Treeview.Heading", background=head, foreground=MUTED[i], relief="flat",
                        borderwidth=0, font=(FONT, 9, "bold"), padding=(8, 8))
        style.map("Suite.Treeview.Heading", background=[("active", SURFACE_2[i])])
        style.layout("Suite.Treeview", [("Suite.Treeview.treearea", {"sticky": "nswe"})])

    def _on_close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()


def main():
    ctk.set_default_color_theme("blue")
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    app = App(args)
    app.mainloop()
