"""Interface gráfica Desktop (Tkinter/TTK) para extração de áudio de vídeos."""

from __future__ import annotations

import ctypes
import os
import threading
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from extractor import (
    AUDIO_FORMATS,
    BITRATE_OPTIONS,
    VIDEO_EXTENSIONS,
    ExtractionCancelled,
    ExtractionError,
    ExtractionOptions,
    extract_audio,
    find_executable,
    format_duration,
    list_videos_in_folder,
    parse_timestamp,
    probe_video,
    validate_time_range,
)

# Paleta moderna escura (Slate / Sky)
BG_MAIN = "#181D24"
BG_CARD = "#212832"
BG_INPUT = "#141920"
BG_HOVER = "#2C3542"
FG_PRIMARY = "#F1F5F9"
FG_SECONDARY = "#94A3B8"
ACCENT = "#0EA5E9"
ACCENT_HOVER = "#38BDF8"
DANGER = "#EF4444"
DANGER_HOVER = "#F87171"
SUCCESS = "#22C55E"
WARNING = "#F59E0B"
BORDER = "#334155"


@dataclass
class QueueItem:
    """Representa um vídeo na fila de conversão."""

    item_id: str
    path: Path
    duration: Optional[float] = None
    has_audio: bool = True
    status: str = "Aguardando"


def _enable_windows_dpi_awareness() -> None:
    """Melhora a nitidez da interface em monitores High-DPI no Windows."""
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


class AudioExtractorApp:
    """Janela principal do Extrator de Áudio de Vídeos."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Extrator de Áudio de Vídeos")
        self.root.configure(bg=BG_MAIN)

        self.ffmpeg_path = find_executable("ffmpeg")
        self.ffprobe_path = find_executable("ffprobe")

        self.queue: dict[str, QueueItem] = {}
        self.path_to_id: dict[Path, str] = {}
        self.last_output_dir: Optional[Path] = None

        self.is_running = False
        self.cancel_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None

        # Variáveis de configuração
        self.include_subfolders_var = tk.BooleanVar(value=False)
        self.format_var = tk.StringVar(value="MP3")
        self.bitrate_var = tk.StringVar(value="192k")
        self.start_time_var = tk.StringVar(value="")
        self.end_time_var = tk.StringVar(value="")
        self.same_folder_var = tk.BooleanVar(value=True)
        self.output_dir_var = tk.StringVar(value="")
        self.overwrite_var = tk.BooleanVar(value=False)

        self.queue_count_var = tk.StringVar(value="0 vídeos na fila")
        self.file_progress_var = tk.DoubleVar(value=0.0)
        self.overall_progress_var = tk.DoubleVar(value=0.0)
        self.status_banner_var = tk.StringVar(
            value="Adicione vídeos ou uma pasta para começar."
        )

        self._configure_styles()
        self._build_ui()
        self._update_bitrate_state()
        self._update_output_dir_state()
        self._check_ffmpeg_status()
        self._fit_window_to_screen()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _fit_window_to_screen(self) -> None:
        """Ajusta o tamanho e centraliza a janela respeitando a resolução da tela."""
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        req_w = self.root.winfo_reqwidth()
        req_h = self.root.winfo_reqheight()

        # Reserva margem para bordas da janela, barra de título e barra de tarefas
        max_w = max(760, screen_w - 60)
        max_h = max(540, screen_h - 110)

        target_w = min(max(960, req_w + 16), max_w)
        target_h = min(max(610, req_h + 10), max_h)

        min_w = min(max(820, req_w), max_w)
        min_h = min(max(520, req_h), max_h)

        pos_x = max(0, (screen_w - target_w) // 2)
        pos_y = max(10, (screen_h - 85 - target_h) // 2)

        self.root.minsize(min_w, min_h)
        self.root.geometry(f"{target_w}x{target_h}+{pos_x}+{pos_y}")

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        default_font = ("Segoe UI", 10)
        bold_font = ("Segoe UI", 10, "bold")
        title_font = ("Segoe UI", 15, "bold")
        section_font = ("Segoe UI", 10, "bold")

        style.configure(".", background=BG_MAIN, foreground=FG_PRIMARY, font=default_font)
        style.configure("TFrame", background=BG_MAIN)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("TLabel", background=BG_MAIN, foreground=FG_PRIMARY)
        style.configure("Card.TLabel", background=BG_CARD, foreground=FG_PRIMARY)
        style.configure("Muted.TLabel", background=BG_MAIN, foreground=FG_SECONDARY, font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background=BG_CARD, foreground=FG_SECONDARY, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG_MAIN, foreground=FG_PRIMARY, font=title_font)
        style.configure("Section.TLabel", background=BG_CARD, foreground=ACCENT_HOVER, font=section_font)

        style.configure(
            "TButton",
            background=BG_HOVER,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            lightcolor=BG_HOVER,
            darkcolor=BG_HOVER,
            padding=(12, 6),
            font=default_font,
        )
        style.map(
            "TButton",
            background=[("active", "#3A4656"), ("disabled", "#1F2630")],
            foreground=[("disabled", "#64748B")],
        )

        style.configure(
            "Primary.TButton",
            background=ACCENT,
            foreground="#0B1117",
            bordercolor=ACCENT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            padding=(18, 9),
            font=bold_font,
        )
        style.map(
            "Primary.TButton",
            background=[("active", ACCENT_HOVER), ("disabled", "#2B3A4A")],
            foreground=[("disabled", "#64748B")],
        )

        style.configure(
            "Danger.TButton",
            background=DANGER,
            foreground="#FFFFFF",
            bordercolor=DANGER,
            lightcolor=DANGER,
            darkcolor=DANGER,
            padding=(14, 9),
            font=bold_font,
        )
        style.map(
            "Danger.TButton",
            background=[("active", DANGER_HOVER), ("disabled", "#2B3A4A")],
            foreground=[("disabled", "#64748B")],
        )

        style.configure(
            "Card.TCheckbutton",
            background=BG_CARD,
            foreground=FG_PRIMARY,
            indicatorbackground=BG_INPUT,
            indicatorforeground=ACCENT_HOVER,
            font=default_font,
        )
        style.map(
            "Card.TCheckbutton",
            background=[("active", BG_CARD)],
            foreground=[("disabled", "#64748B")],
        )

        style.configure(
            "TEntry",
            fieldbackground=BG_INPUT,
            foreground=FG_PRIMARY,
            insertcolor=FG_PRIMARY,
            bordercolor=BORDER,
            padding=(6, 4),
        )
        style.map(
            "TEntry",
            fieldbackground=[("disabled", "#1B212A")],
            foreground=[("disabled", "#64748B")],
        )

        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_HOVER,
            foreground=FG_PRIMARY,
            arrowcolor=FG_PRIMARY,
            bordercolor=BORDER,
            padding=(6, 4),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT), ("disabled", "#1B212A")],
            foreground=[("readonly", FG_PRIMARY), ("disabled", "#64748B")],
            selectbackground=[("readonly", BG_INPUT)],
            selectforeground=[("readonly", FG_PRIMARY)],
        )

        style.configure(
            "Treeview",
            background=BG_INPUT,
            foreground=FG_PRIMARY,
            fieldbackground=BG_INPUT,
            bordercolor=BORDER,
            rowheight=25,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=BG_HOVER,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            font=("Segoe UI", 9, "bold"),
            padding=(6, 5),
        )
        style.map(
            "Treeview",
            background=[("selected", "#1E3A5F")],
            foreground=[("selected", "#FFFFFF")],
        )
        style.map("Treeview.Heading", background=[("active", "#3A4656")])

        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=BG_INPUT,
            background=ACCENT,
            bordercolor=BORDER,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=10,
        )
        style.configure(
            "Overall.Horizontal.TProgressbar",
            troughcolor=BG_INPUT,
            background=SUCCESS,
            bordercolor=BORDER,
            lightcolor=SUCCESS,
            darkcolor=SUCCESS,
            thickness=12,
        )

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=(14, 10))
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=0)  # Cabeçalho
        container.rowconfigure(1, weight=1)  # Fila de vídeos (única área elástica)
        container.rowconfigure(2, weight=0)  # Configurações
        container.rowconfigure(3, weight=0)  # Progresso, botões e log

        # Cabeçalho
        header = ttk.Frame(container)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        title_col = ttk.Frame(header)
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(
            title_col, text="Extrator de Áudio de Vídeos", style="Title.TLabel"
        ).pack(anchor=tk.W)
        ttk.Label(
            title_col,
            text="Converta vídeos individuais ou pastas inteiras para MP3, WAV, M4A, AAC, FLAC ou OGG.",
            style="Muted.TLabel",
        ).pack(anchor=tk.W, pady=(1, 0))

        self.ffmpeg_badge = tk.Label(
            header,
            text="Verificando FFmpeg...",
            bg=BG_CARD,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.ffmpeg_badge.pack(side=tk.RIGHT, anchor=tk.N)

        # Card 1: Fila de Vídeos
        queue_card = ttk.Frame(container, style="Card.TFrame", padding=10)
        queue_card.grid(row=1, column=0, sticky="nsew", pady=(0, 8))

        queue_top = ttk.Frame(queue_card, style="Card.TFrame")
        queue_top.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(queue_top, text="1. Vídeos Selecionados", style="Section.TLabel").pack(
            side=tk.LEFT
        )
        ttk.Label(
            queue_top, textvariable=self.queue_count_var, style="CardMuted.TLabel"
        ).pack(side=tk.RIGHT)

        toolbar = ttk.Frame(queue_card, style="Card.TFrame")
        toolbar.pack(fill=tk.X, pady=(0, 6))

        self.btn_add_files = ttk.Button(
            toolbar, text="+ Adicionar Vídeos", command=self._add_videos
        )
        self.btn_add_files.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_add_folder = ttk.Button(
            toolbar, text="+ Adicionar Pasta", command=self._add_folder
        )
        self.btn_add_folder.pack(side=tk.LEFT, padx=(0, 8))

        self.chk_subfolders = ttk.Checkbutton(
            toolbar,
            text="Incluir subpastas",
            variable=self.include_subfolders_var,
            style="Card.TCheckbutton",
        )
        self.chk_subfolders.pack(side=tk.LEFT, padx=(0, 12))

        self.btn_clear = ttk.Button(
            toolbar, text="Limpar Tudo", command=self._clear_queue
        )
        self.btn_clear.pack(side=tk.RIGHT)

        self.btn_remove = ttk.Button(
            toolbar, text="Remover Selecionados", command=self._remove_selected
        )
        self.btn_remove.pack(side=tk.RIGHT, padx=(0, 6))

        # Tabela de vídeos
        tree_wrap = ttk.Frame(queue_card, style="Card.TFrame")
        tree_wrap.pack(fill=tk.BOTH, expand=True)

        columns = ("file", "duration", "folder", "status")
        self.tree = ttk.Treeview(
            tree_wrap,
            columns=columns,
            show="headings",
            selectmode="extended",
            height=4,
        )
        self.tree.heading("file", text="Arquivo")
        self.tree.heading("duration", text="Duração")
        self.tree.heading("folder", text="Pasta de Origem")
        self.tree.heading("status", text="Status")

        self.tree.column("file", width=270, minwidth=150, anchor=tk.W)
        self.tree.column("duration", width=80, minwidth=65, anchor=tk.CENTER)
        self.tree.column("folder", width=310, minwidth=150, anchor=tk.W)
        self.tree.column("status", width=160, minwidth=110, anchor=tk.W)

        self.tree.tag_configure("done", foreground=SUCCESS)
        self.tree.tag_configure("error", foreground=DANGER_HOVER)
        self.tree.tag_configure("working", foreground=ACCENT_HOVER)
        self.tree.tag_configure("warning", foreground=WARNING)

        scrollbar_y = ttk.Scrollbar(
            tree_wrap, orient=tk.VERTICAL, command=self.tree.yview
        )
        self.tree.configure(yscrollcommand=scrollbar_y.set)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_y.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<Delete>", lambda _e: self._remove_selected())

        # Card 2: Configurações
        settings_card = ttk.Frame(container, style="Card.TFrame", padding=10)
        settings_card.grid(row=2, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(
            settings_card, text="2. Configurações de Extração", style="Section.TLabel"
        ).pack(anchor=tk.W, pady=(0, 6))

        # Linha 1: Formato, Qualidade e Recorte
        row1 = ttk.Frame(settings_card, style="Card.TFrame")
        row1.pack(fill=tk.X, pady=(0, 8))

        # Formato
        fmt_frame = ttk.Frame(row1, style="Card.TFrame")
        fmt_frame.pack(side=tk.LEFT, padx=(0, 14))
        ttk.Label(fmt_frame, text="Formato:", style="Card.TLabel").pack(anchor=tk.W)
        self.cmb_format = ttk.Combobox(
            fmt_frame,
            textvariable=self.format_var,
            values=list(AUDIO_FORMATS.keys()),
            state="readonly",
            width=9,
        )
        self.cmb_format.pack(anchor=tk.W, pady=(2, 0))
        self.cmb_format.bind("<<ComboboxSelected>>", lambda _e: self._update_bitrate_state())

        # Bitrate
        br_frame = ttk.Frame(row1, style="Card.TFrame")
        br_frame.pack(side=tk.LEFT, padx=(0, 18))
        ttk.Label(br_frame, text="Qualidade (Bitrate):", style="Card.TLabel").pack(
            anchor=tk.W
        )
        self.cmb_bitrate = ttk.Combobox(
            br_frame,
            textvariable=self.bitrate_var,
            values=list(BITRATE_OPTIONS),
            state="readonly",
            width=11,
        )
        self.cmb_bitrate.pack(anchor=tk.W, pady=(2, 0))

        # Recorte Início
        start_frame = ttk.Frame(row1, style="Card.TFrame")
        start_frame.pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(start_frame, text="Início (opcional):", style="Card.TLabel").pack(
            anchor=tk.W
        )
        self.ent_start = ttk.Entry(
            start_frame, textvariable=self.start_time_var, width=12
        )
        self.ent_start.pack(anchor=tk.W, pady=(2, 0))

        # Recorte Fim
        end_frame = ttk.Frame(row1, style="Card.TFrame")
        end_frame.pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(end_frame, text="Fim (opcional):", style="Card.TLabel").pack(
            anchor=tk.W
        )
        self.ent_end = ttk.Entry(end_frame, textvariable=self.end_time_var, width=12)
        self.ent_end.pack(anchor=tk.W, pady=(2, 0))

        # Dica + botão limpar recorte
        hint_frame = ttk.Frame(row1, style="Card.TFrame")
        hint_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(
            hint_frame,
            text="Ex: 00:00:15, 01:30 ou 90s",
            style="CardMuted.TLabel",
        ).pack(anchor=tk.W)
        self.btn_clear_trim = ttk.Button(
            hint_frame, text="Limpar Recorte", command=self._clear_trim
        )
        self.btn_clear_trim.pack(anchor=tk.W, pady=(2, 0))

        # Linha 2: Pasta de destino e opções
        row2 = ttk.Frame(settings_card, style="Card.TFrame")
        row2.pack(fill=tk.X, pady=(0, 4))

        self.chk_same_folder = ttk.Checkbutton(
            row2,
            text="Salvar na mesma pasta de cada vídeo",
            variable=self.same_folder_var,
            command=self._update_output_dir_state,
            style="Card.TCheckbutton",
        )
        self.chk_same_folder.pack(side=tk.LEFT, padx=(0, 12))

        self.btn_open_out = ttk.Button(
            row2, text="Abrir Destino", command=self._open_output_dir
        )
        self.btn_open_out.pack(side=tk.RIGHT)

        self.btn_browse_out = ttk.Button(
            row2, text="Escolher Pasta...", command=self._choose_output_dir
        )
        self.btn_browse_out.pack(side=tk.RIGHT, padx=(0, 6))

        self.ent_output_dir = ttk.Entry(
            row2, textvariable=self.output_dir_var
        )
        self.ent_output_dir.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        row3 = ttk.Frame(settings_card, style="Card.TFrame")
        row3.pack(fill=tk.X, pady=(2, 0))
        self.chk_overwrite = ttk.Checkbutton(
            row3,
            text="Sobrescrever arquivos de áudio existentes (se desmarcado, cria sufixo _1, _2...)",
            variable=self.overwrite_var,
            style="Card.TCheckbutton",
        )
        self.chk_overwrite.pack(side=tk.LEFT)

        # Card 3: Progresso, Ações e Log
        action_card = ttk.Frame(container, style="Card.TFrame", padding=10)
        action_card.grid(row=3, column=0, sticky="ew")

        top_action = ttk.Frame(action_card, style="Card.TFrame")
        top_action.pack(fill=tk.X, pady=(0, 6))
        top_action.columnconfigure(0, weight=1)
        top_action.columnconfigure(1, weight=0)

        bars_col = ttk.Frame(top_action, style="Card.TFrame")
        bars_col.grid(row=0, column=0, sticky="ew", padx=(0, 14))

        ttk.Label(
            bars_col, textvariable=self.status_banner_var, style="Card.TLabel"
        ).pack(anchor=tk.W, pady=(0, 4))

        ttk.Progressbar(
            bars_col,
            variable=self.file_progress_var,
            maximum=100.0,
            style="Horizontal.TProgressbar",
        ).pack(fill=tk.X, pady=(0, 4))

        ttk.Progressbar(
            bars_col,
            variable=self.overall_progress_var,
            maximum=100.0,
            style="Overall.Horizontal.TProgressbar",
        ).pack(fill=tk.X)

        btns_col = ttk.Frame(top_action, style="Card.TFrame")
        btns_col.grid(row=0, column=1, sticky="e")

        self.btn_start = ttk.Button(
            btns_col,
            text="▶  Extrair Áudio",
            style="Primary.TButton",
            command=self._start_extraction,
        )
        self.btn_start.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = ttk.Button(
            btns_col,
            text="■  Cancelar",
            style="Danger.TButton",
            command=self._cancel_extraction,
            state=tk.DISABLED,
        )
        self.btn_cancel.pack(side=tk.LEFT)

        # Log compacto
        log_wrap = ttk.Frame(action_card, style="Card.TFrame")
        log_wrap.pack(fill=tk.X, pady=(2, 0))

        self.log_text = tk.Text(
            log_wrap,
            height=3,
            bg=BG_INPUT,
            fg=FG_SECONDARY,
            insertbackground=FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 9),
            state=tk.DISABLED,
            wrap=tk.WORD,
            padx=8,
            pady=4,
        )
        log_scroll = ttk.Scrollbar(
            log_wrap, orient=tk.VERTICAL, command=self.log_text.yview
        )
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)

    def _check_ffmpeg_status(self) -> None:
        if self.ffmpeg_path:
            self.ffmpeg_badge.configure(
                text="● FFmpeg pronto", bg="#132A1F", fg=SUCCESS
            )
            self._append_log(f"FFmpeg detectado: {self.ffmpeg_path}")
        else:
            self.ffmpeg_badge.configure(
                text="● FFmpeg ausente", bg="#33171B", fg=DANGER_HOVER
            )
            self._append_log(
                "AVISO: FFmpeg não encontrado. Instale o FFmpeg para converter vídeos."
            )

    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _update_queue_count(self) -> None:
        total = len(self.queue)
        label = "1 vídeo na fila" if total == 1 else f"{total} vídeos na fila"
        self.queue_count_var.set(label)

    def _update_bitrate_state(self) -> None:
        fmt_key = self.format_var.get().upper()
        lossless = bool(AUDIO_FORMATS.get(fmt_key, {}).get("lossless", False))
        if lossless:
            self.cmb_bitrate.configure(state=tk.DISABLED)
        else:
            self.cmb_bitrate.configure(state="readonly" if not self.is_running else tk.DISABLED)

    def _update_output_dir_state(self) -> None:
        use_same = self.same_folder_var.get()
        state = tk.DISABLED if (use_same or self.is_running) else tk.NORMAL
        self.ent_output_dir.configure(state=state)
        self.btn_browse_out.configure(state=state)

    def _clear_trim(self) -> None:
        self.start_time_var.set("")
        self.end_time_var.set("")

    def _add_videos(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in VIDEO_EXTENSIONS)
        filetypes = [
            ("Arquivos de Vídeo", patterns),
            ("Todos os Arquivos", "*.*"),
        ]
        paths = filedialog.askopenfilenames(
            title="Selecione um ou mais vídeos", filetypes=filetypes
        )
        if paths:
            self._enqueue_paths([Path(p) for p in paths])

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title="Selecione uma pasta com vídeos")
        if not folder:
            return
        recursive = self.include_subfolders_var.get()
        videos = list_videos_in_folder(Path(folder), recursive=recursive)
        if not videos:
            messagebox.showinfo(
                "Nenhum vídeo encontrado",
                "Não foram encontrados arquivos de vídeo compatíveis nessa pasta.",
            )
            return
        self._enqueue_paths(videos)

    def _enqueue_paths(self, paths: list[Path]) -> None:
        added_items: list[QueueItem] = []
        skipped = 0

        for raw_path in paths:
            resolved = raw_path.resolve()
            if resolved in self.path_to_id:
                skipped += 1
                continue
            item_id = self.tree.insert(
                "",
                tk.END,
                values=(resolved.name, "...", str(resolved.parent), "Aguardando"),
            )
            item = QueueItem(item_id=item_id, path=resolved)
            self.queue[item_id] = item
            self.path_to_id[resolved] = item_id
            added_items.append(item)

        self._update_queue_count()
        if added_items:
            self._append_log(f"{len(added_items)} vídeo(s) adicionado(s) à fila.")
            threading.Thread(
                target=self._probe_items_background,
                args=(added_items,),
                daemon=True,
            ).start()
        if skipped:
            self._append_log(f"{skipped} arquivo(s) já estavam na fila e foram ignorados.")

    def _probe_items_background(self, items: list[QueueItem]) -> None:
        for item in items:
            if item.item_id not in self.queue:
                continue
            info = probe_video(item.path, ffprobe_path=self.ffprobe_path)
            self.root.after(0, self._apply_probe_result, item.item_id, info.duration, info.has_audio)

    def _apply_probe_result(
        self, item_id: str, duration: Optional[float], has_audio: bool
    ) -> None:
        item = self.queue.get(item_id)
        if not item:
            return
        item.duration = duration
        item.has_audio = has_audio
        dur_str = format_duration(duration)
        status = item.status
        tag = ""
        if not has_audio:
            status = "Sem faixa de áudio"
            item.status = status
            tag = "warning"
        self.tree.item(
            item_id,
            values=(item.path.name, dur_str, str(item.path.parent), status),
            tags=(tag,) if tag else (),
        )

    def _remove_selected(self) -> None:
        if self.is_running:
            return
        selected = self.tree.selection()
        if not selected:
            return
        for item_id in selected:
            item = self.queue.pop(item_id, None)
            if item:
                self.path_to_id.pop(item.path, None)
            self.tree.delete(item_id)
        self._update_queue_count()

    def _clear_queue(self) -> None:
        if self.is_running:
            return
        self.queue.clear()
        self.path_to_id.clear()
        for child in self.tree.get_children():
            self.tree.delete(child)
        self._update_queue_count()
        self.file_progress_var.set(0.0)
        self.overall_progress_var.set(0.0)
        self.status_banner_var.set("Fila limpa. Adicione vídeos para começar.")

    def _choose_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="Selecione a pasta de destino")
        if folder:
            self.output_dir_var.set(folder)

    def _open_output_dir(self) -> None:
        target: Optional[Path] = None
        if not self.same_folder_var.get() and self.output_dir_var.get().strip():
            target = Path(self.output_dir_var.get().strip())
        elif self.last_output_dir and self.last_output_dir.exists():
            target = self.last_output_dir
        elif self.queue:
            first_item = next(iter(self.queue.values()))
            target = first_item.path.parent

        if target and target.exists():
            try:
                os.startfile(str(target))  # type: ignore[attr-defined]
            except OSError as exc:
                messagebox.showerror("Erro", f"Não foi possível abrir a pasta:\n{exc}")
        else:
            messagebox.showinfo(
                "Pasta indisponível",
                "Escolha uma pasta de destino ou adicione um vídeo primeiro.",
            )

    def _set_controls_running(self, running: bool) -> None:
        self.is_running = running
        normal_state = tk.DISABLED if running else tk.NORMAL

        for widget in (
            self.btn_add_files,
            self.btn_add_folder,
            self.chk_subfolders,
            self.btn_remove,
            self.btn_clear,
            self.ent_start,
            self.ent_end,
            self.btn_clear_trim,
            self.chk_same_folder,
            self.chk_overwrite,
            self.btn_start,
        ):
            widget.configure(state=normal_state)

        self.cmb_format.configure(state=tk.DISABLED if running else "readonly")
        self._update_bitrate_state()
        self._update_output_dir_state()
        self.btn_cancel.configure(state=tk.NORMAL if running else tk.DISABLED)

    def _build_options(self) -> ExtractionOptions:
        start_time = parse_timestamp(self.start_time_var.get())
        end_time = parse_timestamp(self.end_time_var.get())
        validate_time_range(start_time, end_time)

        output_dir: Optional[Path] = None
        if not self.same_folder_var.get():
            raw_dir = self.output_dir_var.get().strip()
            if not raw_dir:
                raise ValueError("Selecione uma pasta de destino ou marque 'Salvar na mesma pasta'.")
            output_dir = Path(raw_dir)

        return ExtractionOptions(
            audio_format=self.format_var.get().upper(),
            bitrate=self.bitrate_var.get(),
            output_dir=output_dir,
            start_time=start_time,
            end_time=end_time,
            overwrite=self.overwrite_var.get(),
        )

    def _start_extraction(self) -> None:
        if self.is_running:
            return

        if not self.ffmpeg_path:
            messagebox.showerror(
                "FFmpeg não encontrado",
                "O FFmpeg não foi encontrado no sistema.\n"
                "Instale o FFmpeg e reinicie o programa.",
            )
            return

        if not self.queue:
            messagebox.showwarning(
                "Lista vazia", "Adicione pelo menos um vídeo antes de extrair o áudio."
            )
            return

        try:
            options = self._build_options()
        except ValueError as exc:
            messagebox.showerror("Configuração inválida", str(exc))
            return

        items = [self.queue[iid] for iid in self.tree.get_children() if iid in self.queue]
        for item in items:
            item.status = "Na fila"
            self._update_tree_status(item.item_id, "Na fila")

        self.cancel_event.clear()
        self.file_progress_var.set(0.0)
        self.overall_progress_var.set(0.0)
        self._set_controls_running(True)
        self._append_log(
            f"Iniciando extração de {len(items)} vídeo(s) em formato {options.audio_format}."
        )

        self.worker_thread = threading.Thread(
            target=self._run_batch_worker,
            args=(items, options),
            daemon=True,
        )
        self.worker_thread.start()

    def _cancel_extraction(self) -> None:
        if not self.is_running:
            return
        self.cancel_event.set()
        self.btn_cancel.configure(state=tk.DISABLED)
        self.status_banner_var.set("Cancelando extração...")
        self._append_log("Solicitação de cancelamento enviada...")

    def _update_tree_status(
        self, item_id: str, status: str, tag: str = ""
    ) -> None:
        item = self.queue.get(item_id)
        if not item or not self.tree.exists(item_id):
            return
        item.status = status
        self.tree.item(
            item_id,
            values=(
                item.path.name,
                format_duration(item.duration),
                str(item.path.parent),
                status,
            ),
            tags=(tag,) if tag else (),
        )

    def _run_batch_worker(
        self, items: list[QueueItem], options: ExtractionOptions
    ) -> None:
        total = len(items)
        succeeded = 0
        failed = 0
        cancelled = False

        for idx, item in enumerate(items, start=1):
            if self.cancel_event.is_set():
                cancelled = True
                self.root.after(0, self._update_tree_status, item.item_id, "Cancelado", "warning")
                continue

            self.root.after(0, self.file_progress_var.set, 0.0)
            self.root.after(
                0,
                self.status_banner_var.set,
                f"Convertendo {idx} de {total}: {item.path.name}",
            )
            self.root.after(
                0, self._update_tree_status, item.item_id, "Convertendo 0%", "working"
            )

            def _on_progress(ratio: float, _iid: str = item.item_id, _idx: int = idx) -> None:
                pct = int(round(ratio * 100))
                overall = ((_idx - 1 + ratio) / total) * 100.0
                self.root.after(0, self.file_progress_var.set, ratio * 100.0)
                self.root.after(0, self.overall_progress_var.set, overall)
                self.root.after(
                    0, self._update_tree_status, _iid, f"Convertendo {pct}%", "working"
                )

            try:
                if not item.has_audio:
                    raise ExtractionError("Este vídeo não possui faixa de áudio.")

                output_path = extract_audio(
                    item.path,
                    options,
                    ffmpeg_path=self.ffmpeg_path,
                    ffprobe_path=self.ffprobe_path,
                    video_duration=item.duration,
                    progress_callback=_on_progress,
                    cancel_event=self.cancel_event,
                )
                succeeded += 1
                self.last_output_dir = output_path.parent
                self.root.after(
                    0, self._update_tree_status, item.item_id, "Concluído", "done"
                )
                self.root.after(
                    0, self._append_log, f"OK: {item.path.name} -> {output_path}"
                )
            except ExtractionCancelled:
                cancelled = True
                self.root.after(
                    0, self._update_tree_status, item.item_id, "Cancelado", "warning"
                )
                self.root.after(0, self._append_log, f"Cancelado: {item.path.name}")
            except (ExtractionError, ValueError, OSError) as exc:
                failed += 1
                short_err = str(exc).splitlines()[0][:80]
                self.root.after(
                    0, self._update_tree_status, item.item_id, f"Erro: {short_err}", "error"
                )
                self.root.after(
                    0, self._append_log, f"ERRO em {item.path.name}: {exc}"
                )

            overall_after = (idx / total) * 100.0
            self.root.after(0, self.overall_progress_var.set, overall_after)

        self.root.after(0, self._finish_batch, total, succeeded, failed, cancelled)

    def _finish_batch(
        self, total: int, succeeded: int, failed: int, cancelled: bool
    ) -> None:
        self._set_controls_running(False)
        if cancelled:
            summary = (
                f"Extração cancelada. Concluídos: {succeeded}/{total}"
                + (f" | Erros: {failed}" if failed else "")
            )
            self.status_banner_var.set(summary)
            self._append_log(summary)
            return

        self.file_progress_var.set(100.0 if succeeded > 0 else 0.0)
        self.overall_progress_var.set(100.0)
        summary = f"Concluído! {succeeded} de {total} áudio(s) extraído(s)."
        if failed:
            summary += f" ({failed} com erro)"
        self.status_banner_var.set(summary)
        self._append_log(summary)

        if failed == 0:
            messagebox.showinfo("Extração concluída", summary)
        else:
            messagebox.showwarning(
                "Extração finalizada com avisos",
                f"{summary}\nConsulte o log abaixo para detalhes dos erros.",
            )

    def _on_close(self) -> None:
        if self.is_running:
            if not messagebox.askyesno(
                "Extração em andamento",
                "Há uma conversão em andamento. Deseja cancelar e sair?",
            ):
                return
            self.cancel_event.set()
        self.root.destroy()


def run_app() -> None:
    """Inicializa e executa a aplicação gráfica."""
    _enable_windows_dpi_awareness()
    root = tk.Tk()
    AudioExtractorApp(root)
    root.mainloop()
